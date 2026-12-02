#!/usr/bin/env bash
# Set up the host helper behind "Update now" (see docs/deployment.md).
#
# Creates the update/ folder the app and the host share, and a systemd user
# unit that runs update.sh when the app leaves a request there. Run it as the
# user that runs Docker for Homebase, from the git clone it's deployed from.
#
# Usage:   ./install-updater.sh            set up (safe to run again)
#          ./install-updater.sh --remove   take it away
set -euo pipefail

cd "$(dirname "$(readlink -f "$0")")"
DIR=$PWD
UNITS=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user

if [ "${1:-}" = --remove ]; then
  systemctl --user disable --now homebase-update.path || true
  rm -f "$UNITS/homebase-update.path" "$UNITS/homebase-update.service"
  systemctl --user daemon-reload
  rm -f update/status/status.json update/request/requested
  echo "Removed. Also take UI_UPDATES and COMPOSE_FILE out of .env, then: docker compose up -d"
  exit 0
elif [ $# -gt 0 ]; then
  echo "Usage: $0 [--remove]" >&2
  exit 2
fi

case $DIR in
  *[!A-Za-z0-9/._-]*) echo "The path $DIR has characters systemd treats specially. Move the clone first." >&2; exit 1 ;;
esac
git rev-parse --git-dir >/dev/null 2>&1 || { echo "$DIR is not a git clone, so it can't be updated with git." >&2; exit 1; }

# The container's user is a different user on the host, so it needs "other"
# access to the two inner folders. The closed outer folder keeps every other
# host user out; Docker mounts the inner ones directly.
mkdir -p update/request update/status
chmod 700 update
chmod 777 update/request
chmod 755 update/status
if [ ! -e update/status/status.json ]; then
  echo '{"state":"idle"}' > update/status/status.json
  chmod 644 update/status/status.json
fi

mkdir -p "$UNITS"
cat > "$UNITS/homebase-update.service" <<EOF
[Unit]
Description=Update Homebase to the latest main
# A request file that can't be removed must not restart this forever.
StartLimitIntervalSec=120
StartLimitBurst=10

[Service]
Type=oneshot
WorkingDirectory=$DIR
ExecStart=$DIR/update.sh
TimeoutStartSec=30min
EOF
cat > "$UNITS/homebase-update.path" <<EOF
[Unit]
Description=Watch for Homebase update requests

[Path]
PathExists=$DIR/update/request/requested

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable homebase-update.path
systemctl --user restart homebase-update.path

if [ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" != yes ]; then
  echo "WARNING: lingering is off, so this only works while you're signed in. Turn it on with:"
  echo "  sudo loginctl enable-linger $(id -un)"
fi
cat <<'EOF'
The helper is ready. To share the folder with the app, add this to .env:
  COMPOSE_FILE=docker-compose.yml:docker-compose.updates.yml
then run: docker compose up -d
EOF
