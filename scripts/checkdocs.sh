#!/usr/bin/env bash
# Check that every Markdown cross-reference in the repo resolves. Windows twin: scripts/checkdocs.ps1
# Usage: scripts/checkdocs.sh [PATH ...]    # default: the whole repo; exit 1 if anything is broken
set -euo pipefail
ORACLE_HOME="${ORACLE_HOME:-$HOME/oracle}"; export ORACLE_HOME
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${ORACLE_PY:-$ORACLE_HOME/venv/bin/python}"
[ -x "$PY" ] || PY=python3
export PYTHONPATH="$REPO"
exec "$PY" -m oracle.docs_check "$@"
