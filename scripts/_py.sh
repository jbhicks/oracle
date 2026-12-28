# Shared helper (source me): sets PY to the Oracle venv python, creating it on first use. Windows twin: scripts/_py.ps1
export ORACLE_HOME="${ORACLE_HOME:-$HOME/oracle}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ORACLE_HOME/venv"; PY="$VENV/bin/python"
if [ ! -x "$PY" ]; then
  python3 -m venv "$VENV" && "$PY" -m pip install -q --upgrade pip && "$PY" -m pip install -q -r "$REPO/requirements.txt"
fi
export PYTHONPATH="$REPO"
