#!/usr/bin/env bash
# Re-verify VERIFIED critical-numbers against their cited sources. Windows twin: scripts/refcheck.ps1
#   ./scripts/refcheck.sh          # fetch, diff, update the baseline
#   ./scripts/refcheck.sh --dry    # report only, do not update the baseline
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${ORACLE_PY:-${ORACLE_HOME:-$HOME/oracle}/venv/bin/python}"
[ -x "$PY" ] || PY=python
exec "$PY" -m oracle.refcheck "$@"
