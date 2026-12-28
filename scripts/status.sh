#!/usr/bin/env bash
# Download progress for Oracle (Linux). Windows twin: scripts/status.ps1
OH="${ORACLE_HOME:-$HOME/oracle}"; REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="$OH/logs/download.log"; LOCK="$OH/logs/download.lock"
if [ -f "$LOCK" ] && kill -0 "$(cat "$LOCK")" 2>/dev/null; then echo "Downloader running (pid $(cat "$LOCK"))"; else echo "Downloader NOT running"; fi
done_n=0; tot_n=0; done_gb=0; tot_gb=0
while IFS=, read -r id name url cat size lic tier shaurl fn; do
  tot_n=$((tot_n+1)); tot_gb=$(awk -v a=$tot_gb -v b=$size 'BEGIN{print a+b}'); d="$OH/corpus/$cat/$fn"
  if [ -f "$d" ] && [ ! -f "$d.aria2" ]; then done_n=$((done_n+1)); done_gb=$(awk -v a=$done_gb -v b=$size 'BEGIN{print a+b}'); fi
done < <({ tail -n +2 "$REPO/manifest/sources.csv"; [ -f "$OH/local/extra_sources.csv" ] && tail -n +2 "$OH/local/extra_sources.csv"; } | awk -F, 'NF>=9 && $3!=""')
echo "Complete: $done_n / $tot_n sources (~$done_gb of ~$tot_gb GB listed)"
echo "Free on drive: $(df -Pk "$OH" | awk 'NR==2{printf "%.1f GB", $4/1048576}')"
echo "--- last aria2 progress line"; grep -E '^\[#' "$LOG" 2>/dev/null | tail -1
echo "--- last log lines"; tail -8 "$LOG" 2>/dev/null
