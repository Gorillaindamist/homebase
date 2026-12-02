#!/usr/bin/env bash
# Run backup.sh every night at 03:15, with a systemd user timer. If the machine
# was off at that time, the backup runs when it's back on.
#
# Usage:   scripts/install-backups.sh            set up (safe to run again)
#          scripts/install-backups.sh --remove   take it away (existing backups stay)
#
# Log:     journalctl --user -u homebase-backup
set -euo pipefail

cd "$(dirname "$(readlink -f "$0")")/.."
DIR=$PWD
UNITS=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
. scripts/host-checks.sh

check_not_sudo
check_user_session

if [ "${1:-}" = --remove ]; then
  systemctl --user disable --now homebase-backup.timer || true
  rm -f "$UNITS/homebase-backup.timer" "$UNITS/homebase-backup.service"
  # Where systemd notes when the timer last ran.
  rm -f "${XDG_DATA_HOME:-$HOME/.local/share}/systemd/timers/stamp-homebase-backup.timer"
  remove_empty_unit_folders "$UNITS"
  systemctl --user daemon-reload
  echo "Removed. The backups already made are still in $DIR/backups."
  exit 0
elif [ $# -gt 0 ]; then
  echo "Usage: $0 [--remove]" >&2
  exit 2
fi

check_files "$DIR" "$UNITS" backups
check_background_docker

mkdir -p "$UNITS"
cat > "$UNITS/homebase-backup.service" <<EOF
[Unit]
Description=Back up the Homebase database

[Service]
Type=oneshot
WorkingDirectory=$DIR
ExecStart=$DIR/backup.sh
TimeoutStartSec=15min
EOF
cat > "$UNITS/homebase-backup.timer" <<EOF
[Unit]
Description=Back up the Homebase database every night

[Timer]
OnCalendar=*-*-* 03:15:00
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemctl --user enable homebase-backup.timer
systemctl --user restart homebase-backup.timer
warn_lingering
echo "Nightly backups are on. They are in $DIR/backups; BACKUP_KEEP in .env says how many to keep (default 14)."
