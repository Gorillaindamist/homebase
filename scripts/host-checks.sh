# shellcheck shell=bash
# Shared by install-updater.sh, install-backups.sh and uninstall.sh (sourced, not run).
# Each check stops with an explanation, before anything is changed.

check_not_sudo() {
  if [ "$(id -u)" = 0 ] && [ -n "${SUDO_USER:-}" ]; then
    echo "Run this without sudo, signed in as the user that runs Homebase: $0" >&2
    exit 1
  fi
}

check_user_session() {
  if ! systemctl --user show-environment >/dev/null 2>&1; then
    echo "Can't reach your systemd user session. Sign in directly (SSH or console), not with su or sudo -i." >&2
    exit 1
  fi
}

# check_files FOLDER UNITS PATH...: systemd can handle the folder's name, and
# the paths that exist are ours.
check_files() {
  local folder=$1 units=$2
  shift 2
  case $folder in
    *[!A-Za-z0-9/._-]*) echo "The path $folder has characters systemd treats specially. Move the clone first." >&2; exit 1 ;;
  esac
  if [ -n "$(find "$@" "$units" -maxdepth 1 ! -user "$(id -u)" -print -quit 2>/dev/null)" ]; then
    echo "Some files belong to another user, probably from using sudo. Fix it with:" >&2
    echo "  sudo chown -R $(id -un): $folder $units" >&2
    exit 1
  fi
}

# As a background service will run it: a docker group added since the last
# restart works in a new terminal, but not there yet.
check_background_docker() {
  if ! systemd-run --user --quiet --wait --collect docker info >/dev/null 2>&1; then
    echo "Background services can't use Docker as $(id -un)." >&2
    if docker info >/dev/null 2>&1; then
      echo "It works in this terminal, so restart this machine and try again." >&2
    else
      echo "Run: sudo usermod -aG docker $(id -un)   (effectively root access), then restart this machine." >&2
    fi
    exit 1
  fi
}

# Folders systemd made for our units, only if nothing else is in them.
remove_empty_unit_folders() {
  rmdir "$1"/default.target.wants "$1"/timers.target.wants "$1" 2>/dev/null || true
}

warn_lingering() {
  if [ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" != yes ]; then
    echo "WARNING: lingering is off, so this only works while you're signed in. Turn it on with:"
    echo "  sudo loginctl enable-linger $(id -un)"
  fi
}
