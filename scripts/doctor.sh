#!/usr/bin/env bash
# Post-install/post-restore health check. Windows twin: scripts/doctor.ps1
# Usage: scripts/doctor.sh [--strict] [--json] [--quick]
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_py.sh"
exec "$PY" -m oracle.doctor "$@"
