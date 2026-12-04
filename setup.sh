#!/usr/bin/env bash
# Set up Homebase with Docker, or change the settings of an existing install.
#
# Usage:   ./setup.sh        (no sudo; asks first where root is needed)
#
# Asks a few questions, writes .env, builds and starts the app, and creates the
# first administrator. Safe to run again: your data, SECRET_KEY and any other
# settings in .env are kept, and the current settings are the defaults.
set -euo pipefail

cd "$(dirname "$(readlink -f "$0")")"
DIR=$PWD
CONTAINER=${CONTAINER:-homebase}
UPDATES_FILE=docker-compose.updates.yml
UNITS=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user

say() { printf '%s\n' "$*"; }
die() { printf '\n%s\n' "$*" >&2; exit 1; }

# ask VARIABLE QUESTION DEFAULT
ask() {
  local answer
  read -r -p "$2${3:+ [$3]}: " answer || die "No answer, so nothing was changed."
  printf -v "$1" '%s' "${answer:-$3}"
}

# yes QUESTION DEFAULT(y|n)
yes() {
  local answer hint='y/N'
  [ "$2" = y ] && hint='Y/n'
  while :; do
    read -r -p "$1 ($hint): " answer || die "No answer, so setup stopped."
    case ${answer:-$2} in [Yy]*) return 0 ;; [Nn]*) return 1 ;; esac
  done
}

# --- .env -------------------------------------------------------------------

# The current value, without quotes or a trailing comment.
get_env() {
  [ -f .env ] || return 0
  sed -n "s/^$1=//p" .env | tail -n 1 |
    sed -e 's/[[:space:]]#.*$//' -e 's/[[:space:]]*$//' -e "s/^\([\"']\)\(.*\)\1\$/\2/"
}

# This machine's address on the network, if it can be told.
address() { { ip -4 route get 1.1.1.1 2>/dev/null || true; } | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1; }

# Edits go through a private copy, so .env is never half written or readable by others.
edit_env() {
  local new
  new=$(umask 077 && mktemp .env.XXXXXX)
  if "$@" < .env > "$new"; then mv -f "$new" .env; else rm -f "$new"; die "Could not write .env."; fi
}

# set_env NAME VALUE: in place of the current line, or of a commented-out
# "# NAME=" line, or at the end.
set_env() {
  local pattern="^$1="
  grep -q "$pattern" .env || pattern="^# *$1="
  NAME=$1 VALUE=$2 PATTERN=$pattern edit_env awk '
    $0 ~ ENVIRON["PATTERN"] { if (!done) print ENVIRON["NAME"] "=" ENVIRON["VALUE"]; done = 1; next }
    { print }
    END { if (!done) print ENVIRON["NAME"] "=" ENVIRON["VALUE"] }'
}

unset_env() { edit_env sed "s/^$1=/# $1=/"; }

# contact_problem VALUE: why push services would refuse it as PUSH_CONTACT, or
# nothing. The same rule as homebase/features/push_keys.py contact_problem().
contact_problem() {
  local host
  case $1 in
    *[[:space:]\#\"\']*) echo "No spaces, quotes or #."; return ;;
    mailto:?*@?*) host=${1##*@} ;;
    https://*)
      host=${1#https://}
      [[ $host =~ ^[A-Za-z0-9_-]+(\.[A-Za-z0-9_.-]+)+$ ]] || { echo "Use https://your-domain, with nothing after the domain."; return; } ;;
    *) echo "Use an email address, or https:// and your domain."; return ;;
  esac
  host=${host,,}
  [[ $host =~ ^[a-z0-9_%-]+(\.[a-z0-9_%-]+)+$ ]] || { echo "That domain doesn't look right."; return; }
  local IFS=. labels
  read -r -a labels <<< "$host"
  case ${labels[-1]} in localhost|localdomain|local|example|invalid|test|lan|home)
    echo "Use a real domain: push services refuse local and example addresses."; return ;;
  esac
  if [ "${labels[-2]}" = example ] || [ "${labels[0]}" = localhost ]; then
    echo "Use a real domain: push services refuse local and example addresses."
  fi
}

# --- Checks, before anything is changed ---------------------------------------

if [ "$(id -u)" = 0 ] && [ -n "${SUDO_USER:-}" ]; then
  die "Run this without sudo, signed in as the user that will run Homebase:
  ./setup.sh"
fi

command -v docker >/dev/null || die "Docker isn't installed. See https://docs.docker.com/engine/install/"
docker compose version >/dev/null 2>&1 ||
  die "The Docker Compose plugin isn't installed. See https://docs.docker.com/compose/install/linux/"
if ! problem=$(docker info 2>&1 >/dev/null); then
  case $problem in
    *"ermission denied"*)
      say "Your user can't use Docker yet. Joining the 'docker' group fixes that."
      say "Members of that group effectively have root access to this machine."
      if yes "Add $(id -un) to the docker group now (uses sudo)?" n; then
        sudo usermod -aG docker "$(id -un)"
        die "Done. Restart this machine so it takes effect everywhere, then run ./setup.sh again."
      fi
      die "Give your user access to Docker, then run ./setup.sh again." ;;
    *) die "Docker isn't responding:
$problem" ;;
  esac
fi

# Files in update/request come from the container's own user, so they don't count.
foreign=$(find . -path ./update/request/requested -prune -o ! -user "$(id -u)" -print -quit 2>/dev/null || true)
[ -z "$foreign" ] || die "Some files here belong to another user ($foreign), probably from using sudo. Fix it with:
  sudo chown -R $(id -un): $DIR"

# The container name is fixed, so a second copy would replace the first one's.
label() { docker inspect -f "{{index .Config.Labels \"com.docker.compose.$1\"}}" "$CONTAINER" 2>/dev/null || true; }
other=$(label project.working_dir)
[ -z "$other" ] || [ "$other" = "$DIR" ] ||
  die "Homebase is already set up on this machine, in $other. Run setup.sh there."

# --- Questions ----------------------------------------------------------------

say "Homebase setup. Press Enter to accept the [suggestion]."
say

timezone=$(get_env TIMEZONE)
say "Time zone:"
say "  1) Central   America/Chicago"
say "  2) Eastern   America/New_York"
say "  3) Mountain  America/Denver"
say "  4) Pacific   America/Los_Angeles"
say "  5) UTC"
while :; do
  ask timezone "Choose a number, or type another name such as Europe/London" "${timezone:-America/Chicago}"
  case $timezone in
    1) timezone=America/Chicago ;;
    2) timezone=America/New_York ;;
    3) timezone=America/Denver ;;
    4) timezone=America/Los_Angeles ;;
    5) timezone=UTC ;;
  esac
  case $timezone in
    */../*|../*|/*|*[!A-Za-z0-9/_+-]*|[0-9]*) ;;
    *) if [ ! -d /usr/share/zoneinfo ] || [ -f "/usr/share/zoneinfo/$timezone" ]; then break; fi ;;
  esac
  say "  That isn't one of the numbers or a time zone name."
  timezone=
done

https_port=$(get_env HTTPS_PORT)
say
say "HTTPS encrypts passwords and keys on your network. It's free, but browsers show a"
say "warning the first time, and AIs need the certificate file. You can change it later."
if yes "Turn on HTTPS?" "$([ -n "$https_port" ] && echo y || echo n)"; then
  while :; do
    ask https_port "  HTTPS port (Portainer also uses 9443)" "${https_port:-9443}"
    if [[ $https_port =~ ^[1-9][0-9]{3,4}$ ]] && [ "$https_port" -ge 1024 ] && [ "$https_port" -le 65535 ]; then break; fi
    say "  Use a number from 1024 to 65535."
    https_port=
  done
  hosts=$(get_env HTTPS_HOSTS)
  if [ -z "$hosts" ]; then
    hosts=$(address)
    hosts=${hosts:+$hosts,}$(uname -n)
  fi
  while :; do
    ask hosts "  Addresses people will use, separated by commas" "$hosts"
    hosts=${hosts//[[:space:]]/}
    # No scheme, path or port. The app checks the rest when it starts.
    if [[ $hosts =~ ^[A-Za-z0-9.:,-]+$ ]] && ! [[ ",$hosts," =~ ,[^:,]+:[0-9]+, ]]; then break; fi
    say "  Only IP addresses or names, without https:// or a port."
    hosts=
  done

  contact=$(get_env PUSH_CONTACT)
  say
  say "  Phone notifications send lock-screen alerts (comments, assignments, reminders)"
  say "  through Apple's, Google's or Mozilla's push service. Every alert carries a contact"
  say "  address they can see, so they can reach you if this server misbehaves."
  if yes "  Turn on phone notifications?" "$([ -n "$contact" ] && echo y || echo n)"; then
    while :; do
      ask contact "  Your email address, or https://your-domain" "${contact#mailto:}"
      contact=${contact%/}
      case $contact in mailto:*|https://*|'') ;; *@*) contact=mailto:$contact ;; esac
      problem=$(contact_problem "$contact")
      [ -n "$problem" ] || break
      say "  $problem"
      contact=
    done
  else
    contact=
  fi
else
  # Phones also get alerts through Tailscale or a reverse proxy, without
  # HTTPS_PORT, so a PUSH_CONTACT set by hand is left as it is.
  https_port='' hosts='' contact=keep
fi

say
updates=n
if [ "$(git symbolic-ref -q --short HEAD 2>/dev/null || true)" != main ]; then
  say "Skipping Update now: it needs a git clone of Homebase on the main branch."
elif ! systemctl --user show-environment >/dev/null 2>&1; then
  say "Skipping Update now: it needs systemd and a normal sign-in (not su or sudo)."
else
  say "Update now lets admins install new versions from the browser."
  say "Anything merged to the project's main branch is then one click away."
  [ -n "$https_port" ] || say "On plain HTTP, use it only on a network you trust."
  if yes "Turn on Update now?" "$([ "$(get_env UI_UPDATES)" = true ] && echo y || echo n)"; then updates=y; fi
fi

say
backups=n
if crontab -l 2>/dev/null | grep -v '^ *#' | grep -qF "$DIR/backup.sh"; then
  say "Nightly backups already run from your crontab."
  backups=cron
elif ! systemctl --user show-environment >/dev/null 2>&1; then
  say "Skipping nightly backups: they need systemd and a normal sign-in (not su or sudo)."
elif yes "Back up the database every night at 03:15?" y; then
  backups=y
fi
if [ "$backups" != n ]; then
  keep=$(get_env BACKUP_KEEP)
  say "  Older backups are deleted. Updates and setup make one too, so 14 is up to two weeks."
  while :; do
    ask keep "  How many backups to keep" "${keep:-14}"
    if [[ $keep =~ ^[1-9][0-9]{0,3}$ ]]; then break; fi
    say "  Use a number from 1 to 9999."
    keep=
  done
fi

# --- Apply ----------------------------------------------------------------------

say
# Before .env: the container can't start without the folders this makes.
if [ "$updates" = y ] && ! scripts/install-updater.sh >/dev/null; then
  say "Update now was left off (see above). Run ./setup.sh again to retry."
  updates=n
fi
if [ "$backups" = y ] && ! scripts/install-backups.sh >/dev/null; then
  say "Nightly backups were left off (see above). Run ./setup.sh again to retry."
  backups=n
elif [ "$backups" != y ] && grep -qxF "WorkingDirectory=$DIR" "$UNITS/homebase-backup.service" 2>/dev/null; then
  scripts/install-backups.sh --remove >/dev/null || say "Nightly backups could not be turned off (see above)."
fi
if { [ "$updates" = y ] || [ "$backups" = y ]; } &&
   [ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null || true)" != yes ]; then
  say "Background services stop when you sign out, unless 'lingering' is on."
  if yes "Turn it on (uses sudo)?" y; then
    sudo loginctl enable-linger "$(id -un)" || say "That didn't work. Later: sudo loginctl enable-linger $(id -un)"
  fi
fi

# The project name decides which data volume is used, so an existing install
# must keep the one it has.
project=$(get_env COMPOSE_PROJECT_NAME)
[ -n "$project" ] || project=$(label project)
if [ -z "$project" ]; then
  folder=$(basename "$DIR" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9_-' | sed 's/^[_-]*//')
  project=homebase
  if [ -n "$folder" ] && docker volume inspect "${folder}_homebase-data" >/dev/null 2>&1; then project=$folder; fi
fi
if docker volume inspect "${project}_homebase-data" >/dev/null 2>&1; then
  say "Keeping the existing data in the Docker volume ${project}_homebase-data."
fi

[ -f .env ] || (umask 077 && cp .env.example .env)
chmod 600 .env
secret=$(get_env SECRET_KEY)
case $secret in
  replace-with-*) secret= ;;
esac
if [ "${#secret}" -lt 32 ]; then
  set_env SECRET_KEY "$(head -c 36 /dev/urandom | base64 | tr '+/' '-_' | tr -d '\n=')"
fi
set_env COMPOSE_PROJECT_NAME "$project"
set_env TIMEZONE "$timezone"
[ "$backups" = n ] || set_env BACKUP_KEEP "$keep"
if [ -n "$https_port" ]; then
  set_env HTTPS_PORT "$https_port"
  set_env HTTPS_HOSTS "$hosts"
else
  unset_env HTTPS_PORT
fi
case $contact in
  keep) ;;
  '') unset_env PUSH_CONTACT ;;
  *) set_env PUSH_CONTACT "$contact" ;;
esac

# Any other files the owner added to COMPOSE_FILE stay.
files=$(get_env COMPOSE_FILE)
files=:${files:-docker-compose.yml}:
files=${files//:$UPDATES_FILE:/:}
[ "$updates" = n ] || files=$files$UPDATES_FILE:
files=${files#:} files=${files%:}
if [ "$files" = docker-compose.yml ]; then unset_env COMPOSE_FILE; else set_env COMPOSE_FILE "$files"; fi
if [ "$updates" = y ]; then set_env UI_UPDATES true; else unset_env UI_UPDATES; fi
# Settings in this shell would override the ones just written.
unset COMPOSE_FILE COMPOSE_PROJECT_NAME HTTPS_PORT

if [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null || true)" = true ]; then
  say "Backing up the database..."
  CONTAINER=$CONTAINER ./backup.sh || die "The backup failed, so Homebase was not restarted. Your new settings are in .env."
fi

say "Building and starting Homebase. The first time takes a few minutes..."
docker compose build --quiet || die "The build failed (see above). Run ./setup.sh again to retry."
if ! docker compose up -d --wait --wait-timeout 180; then
  docker compose logs --tail 20 >&2 || true
  die "Homebase didn't start (see above). Your answers are in .env; run ./setup.sh again to change them.
If a port is already in use, choose another HTTPS port, or see 'Change the published port' in docs/deployment.md."
fi

# --- The first administrator -----------------------------------------------------

users=$(docker compose exec -T homebase python -c '
import sqlite3
from homebase import config
print(sqlite3.connect(config.DATABASE_PATH).execute("SELECT COUNT(*) FROM users").fetchone()[0])' < /dev/null)
if [ "$users" = 0 ]; then
  say
  say "Create your administrator account. The password needs at least 12 characters,"
  say "and isn't shown while you type."
  no_tty=()
  [ -t 0 ] || no_tty=(-T)
  while :; do
    ask admin "Username" admin
    if docker compose exec "${no_tty[@]}" homebase flask --app app:create_app create-admin "$admin"; then break; fi
    yes "Try again?" y || die "Run ./setup.sh again to create the administrator."
  done
fi

# --- The first nightly backup, now, so a problem shows today --------------------------

if [ "$backups" = y ]; then
  say
  if systemctl --user start homebase-backup.service; then
    say "Nightly backups are on, and the first one worked. They are in:"
    say "  $DIR/backups"
    say "The newest $keep are kept. Copy them to another machine now and then: they're lost if this disk fails."
  else
    say "The first nightly backup FAILED. See why with: journalctl --user -u homebase-backup"
  fi
fi

# --- Done ---------------------------------------------------------------------------

say
say "Homebase is running. Open:"
if [ -n "$https_port" ]; then
  IFS=, read -r -a names <<< "$hosts"
  for name in "${names[@]}"; do
    case $name in '') continue ;; *:*) name="[$name]" ;; esac
    say "  https://$name:$https_port"
  done
  say
  say "Your browser will warn about the certificate. Its SHA-256 fingerprint should be:"
  docker compose exec -T homebase python -c '
from homebase import config
from homebase.system import certificates
print("  " + certificates.active(config.HTTPS_DIR)["fingerprint"])' < /dev/null || say "  (see docker compose logs)"
  if [ -n "$contact" ]; then
    say
    say "Phone notifications are on. Phones only accept them from an address they trust:"
    say "  1. Sign in, open Server Status, choose 'Make a certificate phones can trust',"
    say "     and restart Homebase."
    say "  2. On each phone, install the certificate as Server Status shows, add Homebase"
    say "     to the Home Screen, and turn notifications on under Profile."
    say "  The README's 'iPhone and phone notifications' section has the details."
  fi
else
  name=$(address)
  say "  http://${name:-localhost}:8080"
fi
say
say "To change these settings, run ./setup.sh again. To remove Homebase: ./uninstall.sh"
