#!/bin/sh
mkdir -p /app/data
chown -R appuser:appuser /app/data
# APP_PORT is the name used before 1.6.0
PORT="${APP_PORT:-${PORT:-5000}}"
exec su -s /bin/sh -c "exec gunicorn --bind 0.0.0.0:${PORT} --workers 1 --threads 2 --timeout 120 app:app" appuser