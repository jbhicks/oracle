#!/usr/bin/env bash
# Check downloaded library PDFs (manifest/books.csv) open and are not distribution-restricted. Windows twin: scripts/verify_books.ps1
#   scripts/verify_books.sh [-q] [-o ID]     -q = move restricted files to local/quarantine
set -u
. "$(dirname "${BASH_SOURCE[0]}")/_py.sh"
ARGS=()
while getopts "qo:" o; do case $o in q) ARGS+=(--quarantine);; o) ARGS+=(--only "$OPTARG");; *) exit 2;; esac; done
"$PY" -m oracle.verify_books "${ARGS[@]}"
