#!/usr/bin/env bash
# Local web UI on http://127.0.0.1:8090 (localhost only). Windows twin: scripts/web.ps1
source "$(dirname "${BASH_SOURCE[0]}")/_py.sh"
cd "$REPO" && exec "$PY" -m oracle.web --port "${1:-8090}"
