#!/usr/bin/env bash
# kiwix-serve watchdog (Linux). Windows twin: scripts/kiwixd.ps1
# Keeps kiwix-serve serving the ZIM corpus on 127.0.0.1:$PORT.
# Restarts it if it exits; rescans the corpus on every restart so newly
# downloaded ZIMs get picked up. Single-instance via flock.
# Autostart: install as a systemd user service, e.g.
#   systemctl --user enable --now oracle-kiwix.service
# with ExecStart=$ORACLE_HOME/repo/scripts/kiwixd.sh
# Log: $ORACLE_HOME/logs/kiwix-serve.log
set -u

PORT="${1:-8085}"
OH="${ORACLE_HOME:-$HOME/oracle}"
LOG_DIR="$OH/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/kiwix-serve.log"

exec 9>"$LOG_DIR/kiwixd.lock"
if ! flock -n 9; then
    printf '%s watchdog already running; exiting\n' "$(date '+%Y-%m-%dT%H:%M:%S')" >>"$LOG"
    exit 0
fi

log() { printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S')" "$*" >>"$LOG"; }

KS="$(command -v kiwix-serve || true)"
if [ -z "$KS" ]; then
    KS="$(find "$OH/tools" -type f -name kiwix-serve 2>/dev/null | head -1)"
fi
if [ -z "$KS" ]; then log "kiwix-serve not found; exiting"; exit 1; fi

log "watchdog start on 127.0.0.1:$PORT ($KS)"
backoff=5
waiting=0
while true; do
    # The corpus is a symlink onto the external drive. Exiting here made
    # systemd restart the watchdog every few seconds until that drive mounted.
    if [ ! -d "$OH/corpus" ]; then
        if [ "$waiting" -eq 0 ]; then log "corpus is not mounted; waiting"; waiting=1; fi
        sleep 15
        continue
    fi
    waiting=0
    mapfile -t zims < <(find -L "$OH/corpus" -type f -name '*.zim' | while IFS= read -r z; do
        [ -e "$z.aria2" ] || printf '%s\n' "$z"
    done)
    if [ "${#zims[@]}" -eq 0 ]; then log "no complete ZIM files; waiting"; sleep 15; continue; fi
    start=$(date +%s)
    log "starting kiwix-serve with ${#zims[@]} ZIMs"
    "$KS" --address 127.0.0.1 --port "$PORT" "${zims[@]}" >>"$LOG" 2>&1
    code=$?
    runtime=$(( $(date +%s) - start ))
    if [ "$runtime" -lt 10 ]; then
        backoff=$(( backoff * 2 )); [ "$backoff" -gt 60 ] && backoff=60
    else
        backoff=5
    fi
    log "kiwix-serve exited code=$code after ${runtime}s; restart in ${backoff}s"
    sleep "$backoff"
done
