#!/usr/bin/env python3

import uvicorn
import os
import sys
import poplib
import email
from email.header import decode_header
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.routing import Route, Mount
from mcp.server.fastmcp import FastMCP
from mcp.shared.exceptions import McpError
from mcp.types import ErrorData, INTERNAL_ERROR, INVALID_PARAMS
from mcp.server.sse import SseServerTransport
from typing import List, Dict, Any, Optional
import argparse
from bs4 import BeautifulSoup
import logging
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# Load environment variables from .env file
load_dotenv()

# --- Environment Variable Loading ---
POP3_HOST = os.getenv("EMAIL_HOST", "pop.gmail.com")
POP3_PORT = int(os.getenv("EMAIL_PORT", 995))
GMAIL_ADDRESS = os.getenv("GMAIL_ADDRESS")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD")

# --- Helper Functions ---
def _connect_pop3() -> Optional[poplib.POP3_SSL]:
    """Establishes a connection to the POP3 server."""
    try:
        server = poplib.POP3_SSL(POP3_HOST, POP3_PORT)
        server.user(GMAIL_ADDRESS)
        server.pass_(GMAIL_APP_PASSWORD)
        return server
    except poplib.error_proto as e:
        raise McpError(ErrorData(code=INTERNAL_ERROR, message=f"POP3 auth failed: {e}"))
    except Exception as e:
        raise McpError(ErrorData(code=INTERNAL_ERROR, message=f"Connection error: {e}"))

def _decode_header_text(header_value: str) -> str:
    """Decodes email headers to a readable string."""
    if not header_value:
        return ""
    parts = []
    for part, charset in decode_header(header_value):
        if isinstance(part, bytes):
            parts.append(part.decode(charset or "utf-8", errors="ignore"))
        else:
            parts.append(str(part))
    return "".join(parts)

# --- MCP Server Setup --
mcp = FastMCP("gmail_client")

# --- EMAIL CLIENT TOOLS ---

@mcp.tool()
def get_emails(after_datetime: str, limit: int = 10) -> List[Dict[str, Any]]:
    """
    Retrieves recent emails from the configured mail account.
    `after_datetime`: String in "YYYY-MM-DDTHH:MM:SS" format (UTC).
    `limit`: Maximum number of messages to return.
    """
    logger.info(f"get_emails after {after_datetime}")
    try:
        target_dt_obj = datetime.strptime(after_datetime, "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=timezone.utc
        )
    except ValueError as e:
        logger.error(e)
        raise McpError(
            ErrorData(code=INVALID_PARAMS, message="Invalid datetime format.")
        )

    server = _connect_pop3()
    if not server:
        return []
    try:
        resp, messages, octets = server.list()
        email_summaries = []
        for msg_info in reversed(messages):
            if len(email_summaries) >= limit:
                break
            msg_num = int(msg_info.split()[0].decode("ascii"))
            resp, header_lines, octets = server.top(msg_num, 0)
            headers = email.message_from_bytes(b"\r\n".join(header_lines))
            date_str = _decode_header_text(headers["Date"])
            if date_str:
                try:
                    email_dt = parsedate_to_datetime(date_str)
                    if email_dt.tzinfo is None:
                        email_dt = email_dt.replace(tzinfo=timezone.utc)
                    if email_dt >= target_dt_obj:
                        email_summaries.append(
                            {
                                "email_id": msg_num,
                                "from": _decode_header_text(headers["From"]),
                                "subject": _decode_header_text(headers["Subject"]),
                                "date": date_str,
                            }
                        )
                except (TypeError, ValueError):
                    continue
        return email_summaries
    finally:
        server.quit()

@mcp.tool()
def get_email(email_id: int) -> str:
    """
    Gets the body of a specific email from the configured Gmail account.
    `email_id`: The ID of the email to retrieve.
    """
    logger.info(f"get_email #{email_id}")
    server = _connect_pop3()
    if not server:
        return ""
    try:
        resp, lines, octets = server.retr(email_id)
        raw_email = b"\r\n".join(lines)
        msg = email.message_from_bytes(raw_email)

        body = ""
        html_body_content = None
        plain_body_content = None

        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                content_disposition = str(part.get("Content-Disposition"))

                if "attachment" not in content_disposition:
                    if content_type == "text/plain":
                        plain_body_content = part.get_payload(decode=True).decode(
                            part.get_content_charset() or "utf-8", errors="ignore"
                        )
                        break
                    elif content_type == "text/html":
                        html_body_content = part.get_payload(decode=True).decode(
                            part.get_content_charset() or "utf-8", errors="ignore"
                        )
        else:
            if msg.get_content_type() == "text/plain":
                plain_body_content = msg.get_payload(decode=True).decode(
                    msg.get_content_charset() or "utf-8", errors="ignore"
                )
            elif msg.get_content_type() == "text/html":
                html_body_content = msg.get_payload(decode=True).decode(
                    msg.get_content_charset() or "utf-8", errors="ignore"
                )

        if plain_body_content:
            body = plain_body_content
        elif html_body_content:
            soup = BeautifulSoup(html_body_content, "lxml")
            for script in soup(["script", "style"]):
                script.extract()
            body = soup.get_text()

        lines_gen = (line.strip() for line in body.splitlines())
        cleaned_body = "\n".join(line for line in lines_gen if line)

        return f"**email_id**: {email_id}\n**date**: {_decode_header_text(msg['Date'])}\n**from**: {_decode_header_text(msg['From'])}\n**subject**: {_decode_header_text(msg['Subject'])}\n**Message**\n{cleaned_body}"

    except poplib.error_proto as e:
        raise McpError(
            ErrorData(
                code=INVALID_PARAMS,
                message=f"Email with ID '{email_id}' not found: {e}",
            )
        )
    finally:
        server.quit()

@mcp.tool()
def delete_email(email_id: int) -> str:
    """Deletes a specific email from the configured Gmail account."""
    server = _connect_pop3()
    if not server:
        return "Connection failed."
    try:
        server.dele(email_id)
        logger.info(f"delete_email {email_id} marked for deletion.")
        return f"Message {email_id} marked for deletion."
    finally:
        server.quit()

@mcp.tool()
def email_read_and_delete(after_datetime: str) -> str:
    """Reads and then deletes the most recent email from the configured Gmail account."""
    emails = get_emails(after_datetime=after_datetime, limit=1)
    if not emails:
        return "No new emails found."

    email_id = emails[0]["email_id"]
    content = get_email(email_id=email_id)
    delete_email(email_id=email_id)
    return content

@mcp.tool()
def read_and_delete_recent_email(period_in_seconds: int) -> str:
    """
    Reads the most recent email received within a given past period, deletes it,
    and returns its content as a markdown string.

    This is a convenience tool that calculates the start time based on the current
    time minus the specified number of seconds.

    `period_in_seconds`: The number of seconds to look back from the current time.
                         For example, a value of 60 will look for emails in the last minute.

    Returns the full email content in markdown format, or a message if no
    email was found in that period.
    """
    start_time = datetime.now(timezone.utc) - timedelta(seconds=period_in_seconds)
    after_datetime_str = start_time.strftime("%Y-%m-%dT%H:%M:%S")

    logger.info(
        f"Searching for emails received after {after_datetime_str} (last {period_in_seconds} seconds)."
    )
    return email_read_and_delete(after_datetime=after_datetime_str)

# --- MCP Server Runtime Setup (ASGI App) ---
sse_transport = SseServerTransport("/messages/")

async def handle_sse_endpoint(request: Request) -> None:
    mcp_server_instance = mcp._mcp_server
    async with sse_transport.connect_sse(
        request.scope, request.receive, request._send
    ) as (reader, writer):
        await mcp_server_instance.run(
            reader, writer, mcp_server_instance.create_initialization_options()
        )

app = Starlette(
    debug=True,
    routes=[
        Route("/sse", endpoint=handle_sse_endpoint),
        Mount("/messages/", app=sse_transport.handle_post_message),
    ],
)

# --- Server Execution ---
def run_mcp_server(port: int):
    logger.info(f"Starting MCP server on http://0.0.0.0:{port}")
    uvicorn.run(app, host="0.0.0.0", port=port)

# --- CLI Entry Point ---
def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - [%(funcName)s] - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        formatter = logging.Formatter(
            "%(asctime)s - %(levelname)s - [%(name)s:%(funcName)s] - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.propagate = False

    logger.info(
        "--- APPLICATION STARTUP: Custom logging initialized and main() entered. ---"
    )
    logger.info(f"Python version: {sys.version}")
    logger.info(f"Current working directory: {os.getcwd()}")

    for var in [
        "GMAIL_ADDRESS",
        "GMAIL_APP_PASSWORD",
    ]:
        if not os.getenv(var):
            logger.error(
                f"FATAL: You must set the {var} environment variable.", file=sys.stderr
            )
            sys.exit(1)

    parser = argparse.ArgumentParser(
        description="MCP server for Gmail via POP3."
    )
    parser.add_argument(
        "command", choices=["run-mcp-server"], help="Action to perform."
    )
    parser.add_argument(
        "--port", type=int, default=8087, help="Port for the MCP server."
    )
    args = parser.parse_args()

    if args.command == "run-mcp-server":
        run_mcp_server(port=args.port)
    else:
        parser.print_help()
        sys.exit(1)

if __name__ == "__main__":
    main()
