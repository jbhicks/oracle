#!/usr/bin/env bash
# Standing regression battery (retrieval + answer quality). Windows twin: scripts/battery.ps1
#   ./scripts/battery.sh                # CORE structure checks (no LLM)
#   ./scripts/battery.sh --llm          # also answer every question (slow)
#   ./scripts/battery.sh --all --llm    # full generality check including known-weak cases
#   ./scripts/battery.sh --only fishing # entries whose id contains 'fishing'
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${ORACLE_PY:-${ORACLE_HOME:-$HOME/oracle}/venv/bin/python}"
[ -x "$PY" ] || PY=python
exec "$PY" -m oracle.battery "$@"
