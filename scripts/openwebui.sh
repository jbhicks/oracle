#!/usr/bin/env bash
# Open WebUI front end (ChatGPT-style) on http://127.0.0.1:8095, localhost only. Windows twin: scripts/openwebui.ps1
# Usage: openwebui.sh [port] [--background] [--lemonade]
# Install once: python3 -m venv "$ORACLE_HOME/openwebui/venv" && "$ORACLE_HOME/openwebui/venv/bin/pip" install open-webui
ORACLE_HOME="${ORACLE_HOME:-$HOME/oracle}"
ROOT="$ORACLE_HOME/openwebui"; EXE="$ROOT/venv/bin/open-webui"; DATA="$ROOT/data"
PORT=8095; BG=0; LEM=0; ORACLE_PORT="${ORACLE_WEB_PORT:-8090}"
for a in "$@"; do case "$a" in --background) BG=1;; --lemonade) LEM=1;; [0-9]*) PORT="$a";; esac; done
[ -x "$EXE" ] || { echo "Open WebUI is not installed: $EXE (see README, 'Open WebUI front end')" >&2; exit 1; }
mkdir -p "$DATA" "$ORACLE_HOME/logs"
URLS="http://127.0.0.1:$ORACLE_PORT/v1"; KEYS="none"
if [ "$LEM" = 1 ]; then URLS="$URLS;http://127.0.0.1:13305/api/v1"; KEYS="$KEYS;none"; fi  # raw Lemonade models
export DATA_DIR="$DATA" WEBUI_AUTH=False ENABLE_PERSISTENT_CONFIG=False
export ENABLE_OLLAMA_API=False ENABLE_OPENAI_API=True OPENAI_API_BASE_URLS="$URLS" OPENAI_API_KEYS="$KEYS"
export OFFLINE_MODE=True HF_HUB_OFFLINE=1 RAG_EMBEDDING_MODEL_AUTO_UPDATE=False RAG_RERANKING_MODEL_AUTO_UPDATE=False
export ANONYMIZED_TELEMETRY=False DO_NOT_TRACK=True SCARF_NO_ANALYTICS=True
export ENABLE_VERSION_UPDATE_CHECK=False ENABLE_COMMUNITY_SHARING=False ENABLE_SIGNUP=False
export ENABLE_TITLE_GENERATION=False ENABLE_TAGS_GENERATION=False ENABLE_FOLLOW_UP_GENERATION=False
export ENABLE_AUTOCOMPLETE_GENERATION=False ENABLE_SEARCH_QUERY_GENERATION=False ENABLE_RETRIEVAL_QUERY_GENERATION=False
export CORS_ALLOW_ORIGIN="http://127.0.0.1:$PORT;http://localhost:$PORT"
# embedded in the Oracle page (CHAT tab): oracle model preselected, chat id forwarded for the sources panel,
# and only the Oracle page (or Open WebUI itself) may frame it
export DEFAULT_MODELS=oracle ENABLE_FORWARD_USER_INFO_HEADERS=True
export CONTENT_SECURITY_POLICY="frame-ancestors 'self' http://127.0.0.1:$ORACLE_PORT http://localhost:$ORACLE_PORT"
export PYTHONUTF8=1
# Pip-Boy skin: index.html loads /static/custom.css + /static/loader.js (empty hooks); Open WebUI copies
# frontend/static into its static dir at startup, so drop the repo's versions there before each start
THEME="$(cd "$(dirname "$0")/.." && pwd)/openwebui-theme"
PKG="$("$ROOT/venv/bin/python" -c "import importlib.util as u; print(u.find_spec('open_webui').submodule_search_locations[0])")"
if [ -d "$PKG/frontend/static" ] && [ -d "$THEME" ]; then cp -f "$THEME/custom.css" "$THEME/loader.js" "$PKG/frontend/static/"
else echo "warning: Oracle theme not applied ($PKG/frontend/static or $THEME missing)" >&2; fi
cd "$DATA" || exit 1
if [ "$BG" = 1 ]; then
  nohup "$EXE" serve --host 127.0.0.1 --port "$PORT" >"$ORACLE_HOME/logs/openwebui.out" 2>"$ORACLE_HOME/logs/openwebui.err" &
  echo "Open WebUI on http://127.0.0.1:$PORT (pid $!); logs: $ORACLE_HOME/logs/openwebui.out"
else exec "$EXE" serve --host 127.0.0.1 --port "$PORT"; fi