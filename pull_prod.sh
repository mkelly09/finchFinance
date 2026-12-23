#!/bin/bash
# Copy the production database and media/ down to this machine, for testing with real data.
#
#   bash pull_prod.sh              uses the server at 192.168.1.73
#   bash pull_prod.sh 192.168.1.80 uses another address (if the VM's address changed)
#
# Your current local db.sqlite3 is kept first as db.sqlite3.local-backup-<date>-<time>.
# The server copy is taken with SQLite's own backup, so it's whole even while the site is in use,
# and the local database is only replaced once the download has finished and checks out.
set -euo pipefail

HOST="${1:-192.168.1.73}"
REMOTE="finch@$HOST"
REMOTE_PATH="/opt/finchfinance"
cd "$(dirname "$0")"

NEW_DB="db.sqlite3.downloading"
trap 'rm -f "$NEW_DB"' EXIT

echo "Copying the database from $HOST..."
# Runs on the server: make a consistent copy with Python's sqlite3, send it back, delete it.
ssh "$REMOTE" bash -s -- "$REMOTE_PATH/db.sqlite3" > "$NEW_DB" <<'REMOTE_SCRIPT'
set -euo pipefail
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
python3 -c 'import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2])
src.backup(dst); dst.close(); src.close()' "$1" "$tmp"
cat "$tmp"
REMOTE_SCRIPT

if [ "$(head -c 15 "$NEW_DB")" != "SQLite format 3" ]; then
    echo "The download isn't a SQLite database. Your local db.sqlite3 was not changed." >&2
    exit 1
fi

if [ -f db.sqlite3 ]; then
    BACKUP="db.sqlite3.local-backup-$(date +%Y%m%d-%H%M%S)"
    cp -p db.sqlite3 "$BACKUP"
    echo "Kept your old local database as $BACKUP"
fi
mv "$NEW_DB" db.sqlite3

echo "Copying media/ (receipts and pictures)..."
mkdir -p media
scp -r "$REMOTE:$REMOTE_PATH/media/." media/

echo "Done."
