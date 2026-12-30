#!/usr/bin/env bash
# Fetch DailyMed SPL release zips (NLM public release of the FDA SPL corpus) and bundle each
# into corpus/md/dailymed-<part>.md so the indexer can read them. Photos dominate the zips;
# the text is ~2 MB per part. A books.csv row is appended per part when missing.
# Windows twin: scripts/dailymed_spl.ps1
#   scripts/dailymed_spl.sh                          # all 18 human parts (12 OTC + 6 Rx)
#   scripts/dailymed_spl.sh dm_spl_release_human_otc_part1.zip   # specific parts only
set -eu
. "$(dirname "${BASH_SOURCE[0]}")/_py.sh"
DIR="$ORACLE_HOME/local/dailymed"
mkdir -p "$DIR" "$ORACLE_HOME/corpus/md"
BASE="https://dailymed-data.nlm.nih.gov/public-release-files"
if [ $# -ge 1 ]; then PARTS=("$@"); else
  PARTS=()
  for i in $(seq 1 12); do PARTS+=("dm_spl_release_human_otc_part$i.zip"); done
  for i in $(seq 1 6); do PARTS+=("dm_spl_release_human_rx_part$i.zip"); done
fi
MAN="$REPO/manifest/books.csv"
for part in "${PARTS[@]}"; do
  short=$(echo "$part" | sed -E 's/^dm_spl_release_human_//; s/\.zip$//; s/_part([0-9]+)$/p\1/')
  out="$ORACLE_HOME/corpus/md/dailymed-$short.md"
  zip="$DIR/$part"
  if [ -s "$out" ] && grep -q "^dailymed-$short," "$MAN"; then
    echo "skip $part (already bundled)"
    continue
  fi
  if [ ! -s "$zip" ]; then
    echo "fetch $part ..."
    curl -4sL --retry 3 --max-time 3600 "$BASE/$part" -o "$zip.part" && mv "$zip.part" "$zip"
  fi
  echo "bundle $part -> $out"
  (cd "$REPO" && "$PY" -m oracle.spldocs "$out" "$zip")
  md5=$(md5sum "$out" | cut -d' ' -f1)
  gb=$(stat -c %s "$out" | awk '{printf "%.4f", $1/1e9}')
  if ! grep -q "^dailymed-$short," "$MAN"; then
    label=${short%[0-9]*}; n=${short##*[a-z]}
    kind=$([ "$label" = otc ] && echo "over-the-counter" || echo "prescription")
    printf 'dailymed-%s,DailyMed SPL %s drug labels part %s (NLM public release),%s/%s,medical,%s,US gov public domain,3,md5:%s,dailymed-%s.md\n' \
      "$short" "$kind" "$n" "$BASE" "$part" "$gb" "$md5" "$short" >> "$MAN"
  fi
  rm -f "$zip"
done
echo "next: scripts/index.sh -t 3   (picks up the new dailymed-* rows)"
