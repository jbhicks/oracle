#!/usr/bin/env bash
# Ask the library from the command line. Windows twin: scripts/ask.ps1
#   scripts/ask.sh how do I treat a deep cut      (add --no-llm for sources only)
source "$(dirname "${BASH_SOURCE[0]}")/_py.sh"
cd "$REPO" && exec "$PY" -m oracle.query "$@"
