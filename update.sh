#!/usr/bin/env bash
# Update this Homebase install to the latest main, or put the old version back.
#
# Runs on the host, in the git clone Homebase is deployed from. It takes no
# arguments and no input from the web app: the repo is the clone's "origin" and
# the branch is always main. The app can only ask for a run, by creating
# update/request/requested (see scripts/install-updater.sh). That file is never read.
#
# Usage:   ./update.sh            (by hand, or started by homebase-update.service)
#
# Progress and the result go to update/status/status.json for the app. The full
# output goes to the terminal or the journal:
#          journalctl --user -u homebase-update
#
# A version that doesn't become healthy is replaced by the previous image and
# commit. The database is never restored automatically: that would lose
# anything entered since the backup. See docs/deployment.md.
set -euo pipefail

BRANCH=main
SERVICE=homebase
export CONTAINER=${CONTAINER:-homebase}     # backup.sh uses it too
export GIT_TERMINAL_PROMPT=0
WAIT_SECONDS=180

STATE=running STEP=starting MESSAGE='' STARTED='' FINISHED='' FROM='' TO='' BACKUP=''

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# Every value is written by this script (ids, dates, fixed text), so none needs
# JSON escaping. Keep quotes and backslashes out of messages.
write_status() {
  local tmp=update/status/.status.json.tmp
  printf '{"state":"%s","step":"%s","started_at":"%s","finished_at":"%s","from":"%s","to":"%s","backup":"%s","message":"%s"}\n' \
    "$STATE" "$STEP" "$STARTED" "$FINISHED" "$FROM" "$TO" "$BACKUP" "$MESSAGE" > "$tmp"
  chmod 644 "$tmp"
  mv -f "$tmp" update/status/status.json
}

step() { STEP=$1; echo "== $STEP"; write_status; }

# finish STATE MESSAGE: record the result and exit (0 unless it went wrong).
finish() {
  STATE=$1 MESSAGE=$2 FINISHED=$(now)
  write_status
  echo "$STATE: $MESSAGE"
  case $STATE in succeeded|current) exit 0 ;; *) exit 1 ;; esac
}

on_exit() {
  if [ -z "$FINISHED" ]; then
    STATE=failed FINISHED=$(now)
    MESSAGE="The update stopped unexpectedly while $STEP. Check the update log on the server."
    write_status || true
  fi
}

# explain_changes STATUS: what git status found, and what to do about it. Only
# plain characters of the file names are kept, so the JSON stays valid.
explain_changes() {
  local extra edited
  extra=$(sed -n 's/^?? //p' <<< "$1" | names)
  edited=$(sed -n '/^??/!s/^...//p' <<< "$1" | names)
  if [ -n "$extra" ]; then
    printf '%s' "The server copy has files that are not part of Homebase: $extra. Move them out of the Homebase folder, then try again."
  fi
  if [ -n "$edited" ]; then
    printf '%s' "${extra:+ }Homebase files on the server have uncommitted changes: $edited. To see them, run git diff HEAD in the Homebase folder."
  fi
}

# The first three lines as one list.
names() {
  local all
  mapfile -t all < <(tr -cd 'A-Za-z0-9._/ >\n-')
  local list
  list=$(printf '%s, ' "${all[@]:0:3}")
  [ "${#all[@]}" = 0 ] || printf '%s' "${list%, }"
  [ "${#all[@]}" -le 3 ] || printf ' and %s more' "$((${#all[@]} - 3))"
}

# The commit the running container was built from. Versions from before the
# homebase/ folder have these modules at the top level.
running_commit() {
  docker exec "$CONTAINER" python -c '
try:
    from homebase import config
    from homebase.system import status
except ImportError:
    import config, status
print((status.installed_commit(config.BASE_DIR) or {}).get("sha", ""))'
}

# In a function, so bash has read all of it before git replaces this file.
main() {
  cd "$(dirname "$(readlink -f "$0")")"
  mkdir -p update/request update/status

  # First, so a run that fails can't be started again by the same request.
  # rm doesn't follow a symlink; the contents are never looked at.
  rm -rf -- update/request/requested

  exec 9> update/lock
  if ! flock -n 9; then
    echo "Another update is already running."
    exit 1
  fi

  STARTED=$(now)
  trap on_exit EXIT
  trap 'exit 143' TERM
  trap 'exit 130' INT

  step "checking the server"
  [ "$(git symbolic-ref -q --short HEAD || true)" = "$BRANCH" ] ||
    finish failed "The server copy is not on the $BRANCH branch. Nothing was changed."
  local changes
  changes=$(git status --porcelain) || finish failed "Could not read the server copy with git. Nothing was changed."
  [ -z "$changes" ] || finish failed "$(explain_changes "$changes") Nothing was changed."
  FROM=$(running_commit) && [ -n "$FROM" ] ||
    finish failed "Could not tell which version is running. Nothing was changed."

  step "downloading the update"
  timeout 120 git fetch -q origin "+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH" ||
    finish failed "Could not download from GitHub. Nothing was changed."
  TO=$(git rev-parse "refs/remotes/origin/$BRANCH")
  local head
  head=$(git rev-parse HEAD)
  # Both: an earlier run may have been cut off after git moved but before the
  # container was replaced.
  if [ "$head" = "$TO" ] && [ "$FROM" = "$TO" ]; then
    finish current "Already up to date."
  fi
  git merge-base --is-ancestor "$head" "$TO" ||
    finish failed "The server copy has commits that are not on GitHub. Nothing was changed."
  # What to go back to: the running version, if it is in this history.
  local previous=$head
  if git merge-base --is-ancestor "$FROM" "$head" 2>/dev/null; then previous=$FROM; fi

  step "backing up the database"
  local output
  output=$(./backup.sh) || finish failed "The backup failed, so the update was not started."
  echo "$output"
  BACKUP=$(sed -n 's/.*backup ok: \(backups\/[A-Za-z0-9._-]*\).*/\1/p' <<< "$output")

  step "saving the current version"
  local image rollback
  image=$(docker compose config --images "$SERVICE" | head -n 1)
  [ -n "$image" ] || finish failed "Could not find the Docker image name. Nothing was changed."
  case ${image##*/} in *:*) ;; *) image=$image:latest ;; esac
  rollback=${image%:*}:rollback
  docker tag "$(docker inspect -f '{{.Image}}' "$CONTAINER")" "$rollback" ||
    finish failed "Could not keep the current version for a rollback. Nothing was changed."

  step "building the new version"
  # The clone was clean above, so these resets can't lose anyone's work.
  if ! { git merge -q --ff-only "$TO" && docker compose build; }; then
    git reset -q --hard "$previous"
    docker tag "$rollback" "$image" || true
    finish failed "The new version could not be built. The old version is still running."
  fi

  step "restarting Homebase"
  if docker compose up -d --wait --wait-timeout "$WAIT_SECONDS"; then
    finish succeeded "Updated."
  fi
  docker logs --tail 50 "$CONTAINER" 2>&1 || true

  step "rolling back"
  if git reset -q --hard "$previous" && docker tag "$rollback" "$image" &&
     docker compose up -d --no-build --force-recreate --wait --wait-timeout "$WAIT_SECONDS"; then
    finish rolled_back "The new version did not start properly, so the old version was put back. The database was not restored; the backup from before the update is ${BACKUP:-in backups/}."
  fi
  finish rollback_failed "The new version did not start properly and the rollback failed too. Follow the manual recovery steps in docs/deployment.md. The backup from before the update is ${BACKUP:-in backups/}."
}

main "$@"
exit
