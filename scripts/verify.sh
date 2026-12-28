#!/usr/bin/env bash
# Write/verify SHA-256 checksums for the whole corpus (Linux). Windows twin: scripts/verify.ps1
# scripts/verify.sh --write   create $ORACLE_HOME/corpus/SHA256SUMS ; default: verify
OH="${ORACLE_HOME:-$HOME/oracle}"; cd "$OH/corpus" || exit 1
if [ "${1:-}" = "--write" ]; then
  find . -type f ! -name SHA256SUMS ! -name '*.aria2' -print0 | sort -z | xargs -0 sha256sum | sed 's#  \./#  #' > SHA256SUMS && echo "Wrote $OH/corpus/SHA256SUMS"
else
  sha256sum --quiet -c SHA256SUMS && echo "All files match."
fi
