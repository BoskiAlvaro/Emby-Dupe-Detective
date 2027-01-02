FROM python:3.14-slim

# Set working directory
WORKDIR /app

# Install dependencies first (cached layer)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app.py .
COPY templates/ templates/
COPY static/ static/
COPY entrypoint.sh /entrypoint.sh

# Create data directory for persistent config
RUN mkdir -p /app/data

# Non-root user for security
RUN chmod +x /entrypoint.sh && \
    useradd -u 1000 -M -d /tmp -s /sbin/nologin appuser && \
    chown -R appuser:appuser /app

# Environment defaults
ENV PORT=5000 \
    DEBUG=false \
    DATA_DIR=/app/data \
    HOME=/tmp

# Expose port
EXPOSE $PORT

HEALTHCHECK --interval=30s --timeout=10s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request as r; r.urlopen('http://localhost:' + (os.environ.get('APP_PORT') or os.environ.get('PORT') or '5000') + '/')"]

ENTRYPOINT ["/entrypoint.sh"]