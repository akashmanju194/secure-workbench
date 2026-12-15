#!/usr/bin/env bash
# Starts Secure Workbench for this computer only.
set -e
cd "$(dirname "$0")"

echo "Secure Workbench: open http://127.0.0.1:8080"
exec python3 -m uvicorn --factory server.app:create_app --host 127.0.0.1 --port 8080
