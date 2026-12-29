#!/usr/bin/env bash
# Oracle state backup/restore. Windows twin: scripts/backup.ps1
# Usage:
#   scripts/backup.sh                         # small archive: local/, openwebui/data, Lemonade + strixite/oracle-web configs
#   scripts/backup.sh --with-index            # also the RAG index (100+ GB)
#   scripts/backup.sh --with-corpus           # also the corpus (270+ GB)
#   scripts/backup.sh --list  FILE
#   scripts/backup.sh --restore FILE [--target DIR]
# Deliberately does not require the Oracle venv: a restore often runs before it exists.
set -euo pipefail
ORACLE_HOME="${ORACLE_HOME:-$HOME/oracle}"; export ORACLE_HOME
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${ORACLE_PY:-$ORACLE_HOME/venv/bin/python}"
[ -x "$PY" ] || PY=python3
export PYTHONPATH="$REPO"
exec "$PY" -m oracle.backup "$@"
