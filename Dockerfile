# Use a lightweight official Python image as the base
# Using a specific version (e.g., 3.9) for stability
FROM python:3.10-slim
# Set environment variables
# PYTHONUNBUFFERED ensures that Python output is sent straight to the terminal
ENV PYTHONUNBUFFERED 1
# PIP_NO_CACHE_DIR disables the pip cache, reducing image size
ENV PIP_NO_CACHE_DIR 1
# PYTHONDONTWRITEBYTECODE prevents python from writing .pyc files to disc
ENV PYTHONDONTWRITEBYTECODE 1

# Set the working directory inside the container
# All subsequent commands will run from this directory
WORKDIR /app

# Install Python dependencies
# Copy requirements.txt first to leverage Docker's build cache.
# If only code changes, this layer won't be rebuilt.
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt
    
# Copy the rest of the application code into the working directory
# This includes your 'discord_mcp_server.py' script
COPY . .

# Expose the port on which the Uvicorn server will listen
# This informs Docker that the container intends to listen on this port.
# It does NOT publish the port to the host; that's done with -p in 'docker run'.
EXPOSE 8087

# Create a non-root user for security best practices
# This user will run the application
RUN adduser --system --group appuser
USER appuser

# Define the command to run the application when the container starts
# Use the exec form (list of strings) for proper signal handling
# Ensure 'discord_mcp_server.py' matches your actual script name
CMD ["python", "main.py", "run-mcp-server", "--port", "8087"]

# Optional: Add a health check (requires 'curl' or similar)
# For 'slim-buster', you might need to install 'curl' if you use this.
# Example: RUN apt-get update && apt-get install -y curl && rm -rf /var/lib/apt/lists/*
# HEALTHCHECK --interval=30s --timeout=10s --retries=3 \
#   CMD curl -f http://localhost:8087/sse || exit 1
