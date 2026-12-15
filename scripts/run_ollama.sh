#!/bin/sh
# Starts the Ollama model server for this computer only.
# It runs the server program directly, not the menu-bar app, because the app
# updates itself. Cloud models and web search are switched off. So is the server's
# own saved copy of each conversation, which would outlive a chat deleted in the app.
set -e

export OLLAMA_HOST=127.0.0.1:11434
export OLLAMA_NO_CLOUD=1
export OLLAMA_KV_CACHE_DISK_SIZE=0
export OLLAMA_MAX_LOADED_MODELS=1
export OLLAMA_NUM_PARALLEL=1

exec "${OLLAMA_BIN:-/Applications/Ollama.app/Contents/Resources/ollama}" serve
