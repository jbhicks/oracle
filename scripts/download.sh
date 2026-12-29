#!/usr/bin/env bash
# Resumable corpus downloader for the Oracle project (Linux/macOS). Windows twin: scripts/download.ps1
# Reads manifest/sources.csv (Kiwix ZIMs, big files), manifest/books.csv (curated book/manual PDFs)
# and optional $ORACLE_HOME/local/extra_sources.csv (gitignored). Lowest tier first.
# Files under -b GB are fetched together in one parallel aria2 run; bigger files one at a time.
# sha256_url may be a .sha256 URL or an inline "md5:<hex>" / "sha256:<hex>".
# Usage: scripts/download.sh [-t TIER] [-m MIN_FREE_GB] [-n] [-o SOURCE_ID] [-j JOBS] [-b BATCH_MAX_GB]
#   -t 1 Essentials (default), 2 Core, 3 Library, 4 Archive (huge, opt-in)   -n dry run
set -u
TIER=1; MINFREE=100; DRY=0; ONLY=""; JOBS=6; BATCHMAX=1
while getopts "t:m:no:j:b:" o; do case $o in t) TIER=$OPTARG;; m) MINFREE=$OPTARG;; n) DRY=1;; o) ONLY=$OPTARG;; j) JOBS=$OPTARG;; b) BATCHMAX=$OPTARG;; *) exit 2;; esac; done
OH="${ORACLE_HOME:-$HOME/oracle}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$OH/logs" "$OH/corpus" "$OH/local"
LOG="$OH/logs/download.log"
log() { printf '%s %s\n' "$(date +%Y-%m-%dT%H:%M:%S)" "$*" | tee -a "$LOG"; }

LOCK="$OH/logs/download.lock"
if [ -f "$LOCK" ] && kill -0 "$(cat "$LOCK" 2>/dev/null)" 2>/dev/null; then echo "Already running (pid $(cat "$LOCK"))"; exit 0; fi
echo $$ > "$LOCK"; trap 'rm -f "$LOCK"' EXIT

if command -v aria2c >/dev/null; then DL=aria2; else DL=curl; fi
PY="${ORACLE_PY:-$OH/venv/bin/python}"
[ -x "$PY" ] || PY=python3
log "ORACLE_HOME=$OH tier<=$TIER minFree=${MINFREE}GB downloader=$DL"

free_gb() { df -Pk "$OH" | awk 'NR==2{printf "%.1f", $4/1048576}'; }
# Proper CSV parsing (quoted names/licenses contain commas); rows use \x1f (non-whitespace) so empty fields are not collapsed.
rows() {  # manifest rows, lowest tier first, manifest order within a tier
  "$PY" - "$TIER" "$ONLY" "$REPO/manifest/sources.csv" "$REPO/manifest/books.csv" "$OH/local/extra_sources.csv" <<'PYCSV'
import csv, sys
tier_max = float(sys.argv[1]); only = sys.argv[2]
out = []; idx = 0
for p in sys.argv[3:]:
    try:
        with open(p, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                idx += 1
                try:
                    t = int(float(r.get("tier") or 0))
                except (TypeError, ValueError):
                    continue
                if not r.get("url") or t > tier_max or (only and r.get("id") != only):
                    continue
                vals = [str(r.get(k) or "").replace("\x1f", " ").replace("\r", " ").replace("\n", " ")
                        for k in ("id", "name", "url", "category", "size_gb", "license", "tier", "sha256_url", "filename")]
                out.append((t, idx, "\x1f".join(vals)))
    except OSError:
        continue
for _, _, line in sorted(out, key=lambda kv: (kv[0], kv[1])):
    print(line)
PYCSV
}
dest() { echo "$OH/corpus/$1/$2"; }   # category filename
# quarantined = moved aside by verify_books (distribution-restricted); never fetch it again
quarantined() { [ -f "$OH/local/quarantine/$(basename "$1")" ]; }
complete() { quarantined "$1" || { [ -f "$1" ] && [ ! -f "$1.aria2" ]; }; }

need=0; pend=0; total=0
while IFS=$'\x1f' read -r id name url cat size lic tier shaurl fn; do
  total=$((total+1)); d="$(dest "$cat" "$fn")"
  complete "$d" || { pend=$((pend+1)); need=$(awk -v a="$need" -v b="$size" 'BEGIN{print a+b}'); }
done < <(rows)
log "Plan: $total sources, $pend pending, ~${need} GB to fetch, $(free_gb) GB free, reserve ${MINFREE} GB"
if [ "$DRY" = 1 ]; then
  while IFS=$'\x1f' read -r id name url cat size lic tier shaurl fn; do complete "$(dest "$cat" "$fn")" || printf '%-40s t%s %8s GB  %s\n' "$id" "$tier" "$size" "$name"; done < <(rows)
  exit 0
fi

verify() { # $1=dest $2=checksum field
  local want got alg
  case "$2" in
    "") echo nohash; return;;
    md5:*) alg=md5; want=$(echo "${2#md5:}" | tr 'A-F' 'a-f'); got=$(md5sum "$1" | awk '{print $1}');;
    sha256:*) alg=sha256; want=$(echo "${2#sha256:}" | tr 'A-F' 'a-f'); got=$(sha256sum "$1" | awk '{print $1}');;
    *) alg=sha256; want=$(curl -4 -fsSL --max-time 60 "$2" | awk '{print tolower($1)}' | head -1); got=$(sha256sum "$1" | awk '{print $1}');;
  esac
  [ -n "$want" ] && [ "$want" = "$got" ] && echo "$alg-ok" || echo "$alg-MISMATCH want=$want got=$got"
}

fetch_one() { # id size url dest
  local id=$1 size=$2 url=$3 d=$4 ok=0 try
  mkdir -p "$(dirname "$d")"; log "START  $id $size GB $url"
  for try in 1 2 3 4 5; do
    if [ "$DL" = aria2 ]; then
      aria2c -c -x 8 -s 8 -k 4M --max-tries=20 --retry-wait=15 --timeout=60 --connect-timeout=30 --disable-ipv6=true \
        --file-allocation=none --auto-file-renaming=false --allow-overwrite=true --user-agent="Mozilla/5.0" \
        --summary-interval=15 --show-console-readout=false --console-log-level=warn \
        -d "$(dirname "$d")" -o "$(basename "$d")" "$url" 2>&1 | tee -a "$LOG"
    else
      curl -4 -fsS -L -C - --connect-timeout 30 --max-time 3600 --retry 20 --retry-delay 15 --retry-all-errors -A "Mozilla/5.0" -o "$d.part" "$url" 2>&1 | tee -a "$LOG" && [ -f "$d.part" ] && mv -f "$d.part" "$d"
    fi
    complete "$d" && { ok=1; break; }
    log "RETRY  $id attempt $try"; sleep 30
  done
  return $((1-ok))
}

for t in $(rows | cut -d$'\x1f' -f7 | awk '{print int($1)}' | sort -un); do
  batch="$OH/logs/download-batch.rows"; : > "$batch"; seqf="$OH/logs/download-seq.rows"; : > "$seqf"
  used=0
  while IFS=$'\x1f' read -r id name url cat size lic tier shaurl fn; do
    awk -v a="$tier" -v b="$t" 'BEGIN{exit !(int(a)==int(b))}' || continue
    d="$(dest "$cat" "$fn")"
    if quarantined "$d"; then log "QUARAN $id (local/quarantine)"; continue; fi
    if complete "$d"; then log "HAVE   $id $fn"; continue; fi
    if [ "$DL" = aria2 ] && awk -v s="$size" -v b="$BATCHMAX" 'BEGIN{exit !(s<b)}'; then
      if awk -v f="$(free_gb)" -v u="$used" -v s="$size" -v m="$MINFREE" 'BEGIN{exit !((f-u-s)<m)}'; then log "SKIP   $id not enough space (reserve $MINFREE GB)"; continue; fi
      used=$(awk -v a="$used" -v b="$size" 'BEGIN{print a+b}')
      printf '%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\n' "$id" "$name" "$url" "$cat" "$size" "$lic" "$tier" "$shaurl" "$fn" >> "$batch"
    else
      printf '%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\n' "$id" "$name" "$url" "$cat" "$size" "$lic" "$tier" "$shaurl" "$fn" >> "$seqf"
    fi
  done < <(rows)
  if [ -s "$batch" ]; then
    list="$OH/logs/download-batch.txt"
    for pass in 1 2 3; do
      : > "$list"; n=0
      while IFS=$'\x1f' read -r id name url cat size lic tier shaurl fn; do
        d="$(dest "$cat" "$fn")"; complete "$d" && continue
        mkdir -p "$(dirname "$d")"; printf '%s\n  dir=%s\n  out=%s\n' "$url" "$(dirname "$d")" "$(basename "$d")" >> "$list"; n=$((n+1))
      done < "$batch"
      [ "$n" = 0 ] && break
      log "BATCH  pass $pass: $n files, $JOBS parallel"
      aria2c -i "$list" -j "$JOBS" -c -x 2 -s 2 --max-tries=10 --retry-wait=20 --timeout=60 --connect-timeout=30 --disable-ipv6=true \
        --file-allocation=none --auto-file-renaming=false --allow-overwrite=true --user-agent="Mozilla/5.0" \
        --summary-interval=60 --show-console-readout=false --console-log-level=warn --download-result=hide 2>&1 | tee -a "$LOG"
    done
    while IFS=$'\x1f' read -r id name url cat size lic tier shaurl fn; do
      d="$(dest "$cat" "$fn")"
      if complete "$d"; then log "DONE   $id $(verify "$d" "$shaurl")"; else log "FAILED $id"; fi
    done < "$batch"
  fi
  while IFS=$'\x1f' read -r id name url cat size lic tier shaurl fn; do
    d="$(dest "$cat" "$fn")"
    if awk -v f="$(free_gb)" -v s="$size" -v m="$MINFREE" 'BEGIN{exit !((f-s)<m)}'; then log "SKIP   $id not enough space ($(free_gb) GB free, need $size GB + $MINFREE reserve)"; continue; fi
    if fetch_one "$id" "$size" "$url" "$d" < /dev/null; then log "DONE   $id $(verify "$d" "$shaurl")"; else log "FAILED $id"; fi
  done < "$seqf"
done
log "FINISHED tier<=$TIER"
