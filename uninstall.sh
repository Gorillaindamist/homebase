#!/usr/bin/env bash
# Remove Homebase from this machine.
#
# Usage:   ./uninstall.sh        (no sudo)
#
# Removes the container, its images and the background services. Your data (the
# Docker volume) is kept unless you type "delete"; a last backup is made first.
# Last, it offers to delete this folder, so a fresh git clone can take its
# place; backups/ and .env are moved to your home folder first.
set -euo pipefail

cd "$(dirname "$(readlink -f "$0")")"
DIR=$PWD
export CONTAINER=${CONTAINER:-homebase}     # backup.sh uses it too
UNITS=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
. scripts/host-checks.sh

say() { printf '%s\n' "$*"; }
die() { printf '\n%s\n' "$*" >&2; exit 1; }
# yes QUESTION: only a clear yes counts.
yes() {
  local answer
  read -r -p "$1 (y/N): " answer || return 1
  case $answer in [Yy]|[Yy][Ee][Ss]) return 0 ;; *) return 1 ;; esac
}
inspect() { docker inspect -f "$1" "$CONTAINER" 2>/dev/null || true; }

check_not_sudo
docker info >/dev/null 2>&1 || die "Docker isn't responding, or your user can't use it. Nothing was changed."

other=$(inspect '{{index .Config.Labels "com.docker.compose.project.working_dir"}}')
[ -z "$other" ] || [ "$other" = "$DIR" ] || die "The Homebase on this machine runs from $other. Run uninstall.sh there."

# --- What there is -------------------------------------------------------------

# Only services that belong to this folder.
services=()
for name in update backup; do
  if grep -qxF "WorkingDirectory=$DIR" "$UNITS/homebase-$name.service" 2>/dev/null; then services+=("$name"); fi
done
if [ ${#services[@]} -gt 0 ]; then
  check_user_session
  for name in "${services[@]}"; do
    case $(systemctl --user is-active "homebase-$name.service" 2>/dev/null || true) in
      active|activating) die "An update or backup is running. Try again when it's finished." ;;
    esac
  done
fi

project=$(inspect '{{index .Config.Labels "com.docker.compose.project"}}')
[ -n "$project" ] || project=$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' .env 2>/dev/null | tail -n 1 || true)
volume=$(inspect '{{range .Mounts}}{{if eq .Destination "/app/data"}}{{.Name}}{{end}}{{end}}')
[ -n "$volume" ] || volume=${project:+${project}_homebase-data}
if [ -n "$volume" ] && ! docker volume inspect "$volume" >/dev/null 2>&1; then volume=; fi
image=$(inspect '{{.Config.Image}}')
[ -n "$image" ] || image=${project:+$project-homebase}
running=$(inspect '{{.State.Running}}')

# --- Questions -------------------------------------------------------------------

say "This removes Homebase from this machine: the app and its background services."
read -r -p "Continue? (y/N): " answer || die "Nothing was changed."
case $answer in [Yy]*) ;; *) die "Nothing was changed." ;; esac

delete=n
if [ -n "$volume" ]; then
  say
  say "Your data (cards, accounts, API keys, activity log, certificates) is in the"
  say "Docker volume $volume. Keep it, and ./setup.sh brings everything back."
  if [ "$running" = true ]; then
    say "If you delete it, a last backup is saved in $DIR/backups first."
  else
    say "Homebase isn't running, so NO last backup can be made before deleting."
  fi
  read -r -p "Type delete to delete the data, or press Enter to keep it: " answer || die "Nothing was changed."
  case $answer in
    delete) delete=y ;;
    '') ;;
    *) die "That was neither, so nothing was changed." ;;
  esac
fi

# --- Remove ------------------------------------------------------------------------

say
if [ "$delete" = y ] && [ "$running" = true ]; then
  say "Making a last backup..."
  ./backup.sh || die "The backup failed, so nothing was removed."
  # What backup.sh leaves out. Either may not exist.
  last=backups/uninstall-$(date +%Y%m%d-%H%M%S)
  (umask 077 && mkdir -p "$last")
  for path in activity.log activity.log.1 archive-exports; do
    if docker exec "$CONTAINER" test -e "/app/data/$path"; then
      docker cp "$CONTAINER:/app/data/$path" "$last/" >/dev/null || die "Could not save $path, so nothing was removed."
    fi
  done
fi

for name in ${services[@]+"${services[@]}"}; do
  case $name in
    update) scripts/install-updater.sh --remove >/dev/null ;;
    backup) scripts/install-backups.sh --remove >/dev/null ;;
  esac
done

if [ -n "$(inspect '{{.Id}}')" ]; then
  docker stop "$CONTAINER" >/dev/null || true   # lets SQLite finish
  docker rm -f "$CONTAINER" >/dev/null
fi
docker rm -f homebase-checks >/dev/null 2>&1 || true
if [ -n "$project" ]; then docker network rm "${project}_default" "${project}_checks" >/dev/null 2>&1 || true; fi
if [ -n "$image" ]; then
  # "rollback" is the previous version, kept by update.sh.
  for tag in "$image" "${image%:latest}:rollback"; do docker image rm "$tag" >/dev/null 2>&1 || true; done
fi
if [ "$delete" = y ]; then
  docker volume rm "$volume" >/dev/null || die "The volume $volume could not be deleted. Homebase itself is removed."
  # Connected tools' keys. Not in the backup.
  docker volume rm "${project}_homebase-checks" "${project}_homebase-checks-keys" >/dev/null 2>&1 || true
fi

# Only used between the app and the update helper; setup.sh makes it again.
rm -rf update || say "Could not delete $DIR/update. Try: sudo rm -rf $(printf '%q' "$DIR/update")"

say "Homebase is removed."
say
if [ "$delete" = y ]; then
  say "Your data is deleted. The last backups are in $DIR/backups."
elif [ -n "$volume" ]; then
  say "Your data is still in the Docker volume $volume. To use it again: ./setup.sh"
  say "Keep .env too: it has the SECRET_KEY and the name of the volume."
fi
if crontab -l 2>/dev/null | grep -v '^ *#' | grep -qF "$DIR/"; then
  say
  say "Your crontab still has a line for this folder. Remove it with: crontab -e"
fi

# --- System settings setup.sh may have changed ---------------------------------------

# There's no telling whether setup.sh or someone else turned these on, so ask.
# Rootless Docker needs lingering itself, and doesn't use the docker group.
user=$(id -un)
if ! docker info -f '{{.SecurityOptions}}' 2>/dev/null | grep -q rootless; then
  if [ "$(loginctl show-user "$user" -p Linger --value 2>/dev/null || true)" = yes ]; then
    say
    say "Lingering is on: your background services run while you're signed out."
    say "Keep it if you have any others."
    if yes "Turn it off (uses sudo)?"; then
      sudo loginctl disable-linger "$user" || say "That didn't work. Later: sudo loginctl disable-linger $user"
    fi
  fi
  if getent group docker | cut -d: -f4 | tr , '\n' | grep -qxF "$user"; then
    say
    say "You're in the docker group, so you can use Docker without sudo."
    say "Keep it if you use Docker for anything else."
    if yes "Leave the group (uses sudo)?"; then
      if sudo gpasswd -d "$user" docker >/dev/null; then
        say "Done. It takes effect the next time you sign in."
      else
        say "That didn't work. Later: sudo gpasswd -d $user docker"
      fi
    fi
  fi
fi
say
say "Docker itself and firewall rules weren't changed."

# --- This folder ---------------------------------------------------------------------

# Last, because everything above runs from it. A new git clone needs it gone, so
# offer that, after moving out what isn't in git and may be wanted.
case "$HOME/" in "$DIR"/*) exit 0 ;; esac   # never the home folder or above it
[ "$DIR" != / ] || exit 0
keep=()
for path in backups .env data homelab admin-credentials.txt; do
  if [ -f "$path" ] || { [ -d "$path" ] && [ -n "$(ls -A "$path" 2>/dev/null)" ]; }; then keep+=("$path"); fi
done
saved=$HOME/homebase-saved-$(date +%Y%m%d-%H%M%S)
changes=$(git status --porcelain 2>/dev/null | head -n 5 || true)
origin=$(git remote get-url origin 2>/dev/null || true)
[ -n "$origin" ] || origin=https://github.com/Gorillaindamist/homebase.git

say
say "This folder is still here: $DIR"
say "Delete it to start again with a fresh git clone."
if [ ${#keep[@]} -gt 0 ]; then
  say "First, these are moved to $saved:"
  say "  ${keep[*]}"
fi
if [ -n "$changes" ]; then
  say "It has changes that aren't in the repository. They would be lost:"
  printf '  %s\n' "$changes"
fi
yes "Delete this folder?" || exit 0

if [ ${#keep[@]} -gt 0 ]; then
  (umask 077 && mkdir -p "$saved") || die "Could not make $saved, so the folder is kept."
  mv -- "${keep[@]}" "$saved/" || die "Could not move everything to $saved, so the folder is kept."
fi
cd /
if ! rm -rf -- "$DIR" 2>/dev/null; then
  die "Some of it could not be deleted. Try: sudo rm -rf $(printf '%q' "$DIR")"
fi
say "Deleted $DIR."
[ ${#keep[@]} -eq 0 ] || say "Your backups and settings are in $saved."
say
say "To install again (your shell is still in the deleted folder, so cd first):"
say "  cd $(printf '%q' "$(dirname "$DIR")")"
say "  git clone $(printf '%q' "$origin") $(printf '%q' "$(basename "$DIR")")"
say "  cd $(printf '%q' "$(basename "$DIR")") && ./setup.sh"
if [ "$delete" != y ] && [ -n "$volume" ] && [ "$project" != homebase ] &&
   [ "$project" != "$(basename "$DIR")" ] && [ -f "$saved/.env" ]; then
  say "To use the data in $volume again, copy $saved/.env into the new folder before ./setup.sh."
fi
