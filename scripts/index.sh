#!/usr/bin/env bash
# Build / update the RAG index (incremental, resumable). Windows twin: scripts/index.ps1
#   scripts/index.sh -t 1            Essentials, foreground
#   scripts/index.sh -w 10 -b        everything, picks up new downloads, background; log: logs/index.log
#   scripts/index.sh -s              status
source "$(dirname "${BASH_SOURCE[0]}")/_py.sh"
TIER=9; ONLY=""; WATCH=0; HOURS=0; BG=0
while getopts "t:o:w:H:bsr" o; do case $o in
  t) TIER=$OPTARG;; o) ONLY=$OPTARG;; w) WATCH=$OPTARG;; H) HOURS=$OPTARG;; b) BG=1;;
  s) exec "$PY" -m oracle.ingest --status;; r) exec "$PY" -m oracle.ingest --ref;; *) exit 2;; esac; done
A=(-m oracle.ingest --tier "$TIER" --watch "$WATCH" --hours "$HOURS"); [ -n "$ONLY" ] && A+=(--only "$ONLY")
if [ $BG = 1 ]; then
  cd "$REPO" && nohup "$PY" "${A[@]}" > "$ORACLE_HOME/logs/index.out" 2>&1 &
  echo "Indexer started in background (pid $!). Progress: logs/index.log or scripts/index.sh -s"
else cd "$REPO" && exec "$PY" "${A[@]}"; fi
