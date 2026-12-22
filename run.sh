#!/usr/bin/env bash
# Starts Secure Workbench for this computer only, inside macOS's sandbox:
# the model server, the code runner and the app, each under its own rules.
# If the sandbox cannot start, nothing starts. Press Ctrl-C to stop all three.
set -e
cd "$(dirname "$0")"

exec python3 -m server.launch
