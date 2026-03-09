# POP3 MCP server
```
 mcp-email-client:
    image: pop3_mcp:latest
    command: python main.py run-mcp-server --port 8087
    restart: unless-stopped
    environment:
    - EMAIL_HOST=mail.automaticno.net
    ports:
      - "9087:8087"
```

