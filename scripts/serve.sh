#!/usr/bin/env bash
# Serve every ZIM in the corpus with kiwix-serve (Linux). Windows twin: scripts/serve.ps1
PORT="${1:-8085}"; OH="${ORACLE_HOME:-$HOME/oracle}"
KS="$(command -v kiwix-serve || find "$OH/tools" -name kiwix-serve -type f 2>/dev/null | head -1)"
[ -z "$KS" ] && { echo "kiwix-serve not found. Run scripts/bootstrap.sh first." >&2; exit 1; }
mapfile -t Z < <(find -L "$OH/corpus" -name '*.zim' ! -exec test -e '{}.aria2' ';' -print)
[ ${#Z[@]} -eq 0 ] && { echo "No complete ZIM files yet." >&2; exit 1; }
echo "Serving ${#Z[@]} ZIMs on http://localhost:$PORT"
exec "$KS" --port "$PORT" "${Z[@]}"
