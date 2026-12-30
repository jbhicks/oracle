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
  # Own systemd-run scope. The 2026-12-30 OOM killed the desktop cgroup that hosted the OpenCode
  # server; the indexer ran as its child and died with it. A scope lands as a sibling under
  # app.slice, so it survives the caller's cgroup being killed (oomd still weighs it by its own
  # pressure). Plain nohup where systemd-run is missing. Windows twin: Start-Process already
  # detaches, and there is no oomd there — no wrapper needed (see scripts/index.ps1).
  if command -v systemd-run >/dev/null 2>&1; then
    unit="oracle-index-$(date +%s)"
    cd "$REPO" && nohup systemd-run --user --scope --quiet --collect --unit="$unit" \
      --working-directory="$REPO" "$PY" "${A[@]}" > "$ORACLE_HOME/logs/index.out" 2>&1 &
    echo "Indexer started in background (scope $unit). Progress: logs/index.log or scripts/index.sh -s"
  else
    cd "$REPO" && nohup "$PY" "${A[@]}" > "$ORACLE_HOME/logs/index.out" 2>&1 &
    echo "Indexer started in background (pid $!). Progress: logs/index.log or scripts/index.sh -s"
  fi
else cd "$REPO" && exec "$PY" "${A[@]}"; fi
