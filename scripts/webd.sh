#!/usr/bin/env bash
# Oracle web UI. The index database is a symlink onto the external drive.
# Loading Python before that drive is mounted spends a core and then exits,
# and Restart=always repeats it. Sleep here until the file is reachable,
# then replace this process with the server.
set -u
OH="${ORACLE_HOME:-$HOME/oracle}"
DB="$OH/index/oracle.db"
PORT="${1:-8090}"
if [[ ! -e $DB ]]; then
    echo "oracle-web: waiting for $DB"
    while [[ ! -e $DB ]]; do
        sleep 15
    done
    echo "oracle-web: index database is available"
fi
cd "$OH/repo"
exec "$OH/venv/bin/python" -m oracle.web --port "$PORT"
