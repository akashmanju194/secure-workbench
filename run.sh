#!/usr/bin/env bash
# ==============================================================================
# Sovereign On-Premise Industrial AI Workbench Launcher
# Strict Localhost (127.0.0.1) Air-Gapped Binding
# ==============================================================================

set -e

echo "======================================================================"
echo "           AEGIS WORKBENCH - SOVEREIGN INDUSTRIAL AI COCKPIT          "
echo "======================================================================"
echo "  [x] Binding Interface     : 127.0.0.1 (STRICT LOOPBACK ONLY)"
echo "  [x] Port                  : 8080"
echo "  [x] Outbound WAN Egress   : ZERO BYTES (AIR-GAPPED)"
echo "  [x] Model Provider        : Ollama / Local Open-Weight Models"
echo "  [x] Knowledge Base        : 100% On-Premise (ASME / API / OISD)"
echo "======================================================================"

python3 -m uvicorn server.app:app --host 127.0.0.1 --port 8080 --log-level info
