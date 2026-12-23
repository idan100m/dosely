#!/bin/sh
# Starts the online version (see web.py). The host chooses the port and puts it in PORT.
set -e
# Add the demo drugs. It skips what is already there, so it is safe on every start.
python -m server.seed
# --proxy-headers: the host handles HTTPS and tells us so in extra headers.
# --ws-max-size: the app's own messages are small, so refuse anything over 1 MB.
exec uvicorn web:app --host 0.0.0.0 --port "${PORT:-10000}" --proxy-headers --forwarded-allow-ips "*" \
    --ws-max-size 1000000
