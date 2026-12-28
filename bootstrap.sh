#!/usr/bin/env bash
# Top-level entry: runs scripts/bootstrap.sh. Windows twin: bootstrap.ps1
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/bootstrap.sh" "$@"
