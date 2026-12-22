#!/bin/sh
# Starts only the Ollama model server, for this computer only, inside macOS's sandbox.
# ./run.sh already does this, so this is for running the model server on its own.
# It runs the server program directly, not the menu-bar app, because the app
# updates itself. The settings it uses are in server/launch.py (start_ollama):
# cloud models, web search and the server's own saved copy of each conversation are off.
set -e
cd "$(dirname "$0")/.."

exec python3 -m server.launch ollama
