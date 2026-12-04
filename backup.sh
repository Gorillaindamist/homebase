#!/usr/bin/env bash
# Back up the Homebase SQLite database from the running container.
#
# Uses SQLite's online backup API inside the container, so the snapshot is
# consistent while the app is running (a plain file copy is not safe in WAL
# mode). Checks the snapshot's integrity, copies it to ./backups, and keeps
# the newest $KEEP automatic backups. Manual backups (any other file name in
# ./backups) are never pruned.
#
# Usage:   ./backup.sh            (run from anywhere; uses the script's dir)
# Cron:    15 3 * * * /path/to/backup.sh >> /path/to/backups/backup.log 2>&1
set -euo pipefail

cd "$(dirname "$(readlink -f "$0")")"
CONTAINER=${CONTAINER:-homebase}
# How many automatic backups to keep: $KEEP, else BACKUP_KEEP in .env, else 14.
if [ -z "${KEEP:-}" ] && [ -f .env ]; then
  KEEP=$(sed -n 's/^BACKUP_KEEP=//p' .env | tail -n 1 | sed 's/#.*//' | tr -d "\"' \t\r")
fi
KEEP=${KEEP:-14}
STAMP=$(date +%Y%m%d-%H%M%S)
SNAPSHOT=/app/data/.backup-$STAMP.db
DEST=backups/homebase-auto-$STAMP.db

mkdir -p backups
chmod 700 backups
trap 'docker exec "$CONTAINER" rm -f "$SNAPSHOT" >/dev/null 2>&1 || true' EXIT

docker exec "$CONTAINER" python -c '
import sqlite3, sys
src = sqlite3.connect("/app/data/homebase.db")
dst = sqlite3.connect(sys.argv[1])
src.backup(dst)
src.close()
result = dst.execute("PRAGMA integrity_check").fetchone()[0]
dst.close()
if result != "ok":
    sys.exit("integrity check failed: " + result)
' "$SNAPSHOT"

docker cp "$CONTAINER:$SNAPSHOT" "$DEST" >/dev/null
chmod 600 "$DEST"

# Keys kept with their database copy, readable only by you:
# - the phone notification key (see push_keys.py): restoring it with the
#   database keeps phones' notifications working;
# - Homebase's own CA (see certificates.py), if one was made: restoring it
#   means phones and AIs that installed it keep trusting the board.
keep_copy() {  # keep_copy PATH-IN-CONTAINER SUFFIX
  local dest=${DEST%.db}.$2
  if docker exec "$CONTAINER" test -f "$1"; then
    (umask 077 && docker cp "$CONTAINER:$1" "$dest" >/dev/null)
    chmod 600 "$dest"
  fi
}
keep_copy /app/data/push/vapid_private.pem vapid.pem
keep_copy /app/data/https/ca.key ca.key
keep_copy /app/data/https/ca.crt ca.crt

# Tell the app when the last good backup was (Server Status reads it).
docker exec "$CONTAINER" sh -c 'date -u +%Y-%m-%dT%H:%M:%SZ > /app/data/last-backup' ||
  echo "WARNING: backup made, but Server Status couldn't be told about it." >&2

# Prune old automatic backups, newest first; keep $KEEP.
if [[ $KEEP =~ ^[1-9][0-9]{0,3}$ ]]; then
  { ls -1t backups/homebase-auto-*.db 2>/dev/null || true; } | tail -n +"$((KEEP + 1))" | xargs -r rm -f --
  # A key copy goes when its database copy has gone.
  for key in backups/homebase-auto-*.vapid.pem backups/homebase-auto-*.ca.key backups/homebase-auto-*.ca.crt; do
    base=${key%.vapid.pem}; base=${base%.ca.key}; base=${base%.ca.crt}
    if [ -e "$key" ] && [ ! -e "$base.db" ]; then rm -f -- "$key"; fi
  done
else
  # A typo must not delete backups, nor stop new ones.
  echo "WARNING: BACKUP_KEEP must be a number from 1 to 9999, not '$KEEP'. No old backups were deleted." >&2
fi

echo "$(date -Is) backup ok: $DEST ($(stat -c %s "$DEST") bytes)"
