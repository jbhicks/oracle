#!/usr/bin/env bash
# Bundle the Meshtastic docs (Docusaurus Markdown, meshtastic/meshtastic repo) into
# $ORACLE_HOME/corpus/md/meshtastic-docs.md so the indexer can read them (ingest learned .md).
# Windows twin: scripts/meshtastic_docs.ps1
#   scripts/meshtastic_docs.sh            # clone/update the docs repo under local/, rebuild the bundle
#   scripts/meshtastic_docs.sh -k         # keep the bundle even if the clone fails (stale is fine)
set -eu
. "$(dirname "${BASH_SOURCE[0]}")/_py.sh"
KEEP=0
[ "${1:-}" = "-k" ] && KEEP=1
SRC="$ORACLE_HOME/local/meshtastic-src"
OUT="$ORACLE_HOME/corpus/md/meshtastic-docs.md"
if [ -d "$SRC/.git" ]; then
  git -C "$SRC" fetch -q --depth 1 origin && git -C "$SRC" reset -q --hard origin/HEAD
else
  mkdir -p "$(dirname "$SRC")"
  git clone -q --depth 1 --filter=blob:none --sparse https://github.com/meshtastic/meshtastic.git "$SRC"
  git -C "$SRC" sparse-checkout set docs
fi
if [ ! -d "$SRC/docs" ]; then
  echo "clone has no docs/ (offline?)" >&2; [ $KEEP = 1 ] && exit 0; exit 1
fi
cd "$REPO" && "$PY" -m oracle.meshdocs "$SRC/docs" "$OUT"
echo "next: scripts/index.sh -o meshtastic-docs"
