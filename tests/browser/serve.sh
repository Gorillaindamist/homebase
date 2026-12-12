#!/bin/sh
# Homebase on 127.0.0.1:8091 with freshly seeded sample data, for check.js, and
# the checks process beside it (see homebase/system/checks.py).
# Each start is a clean slate. Restart after template or Python changes: Flask caches templates.
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
S=${SANDBOX:-/tmp/homebase-browser-checks}
mkdir -p "$S/update"
rm -rf "$S"/hb.db* "$S"/activity.log* "$S/checks" "$S/checks-keys"
cd "$ROOT"
.venv/bin/python tests/browser/seed.py "$S/hb.db" >/dev/null
export CHECKS_DIR=$S/checks CHECKS_KEYS_DIR=$S/checks-keys
.venv/bin/python -m homebase.system.checks &
trap "kill $!" EXIT
DATABASE_PATH=$S/hb.db SECRET_KEY=browser-checks-secret-browser-checks-secret PORT=8091 HOST=127.0.0.1 \
  HOMEBASE_SCHEDULER=0 PUSH_ENABLED=false ACTIVITY_LOG_PATH=$S/activity.log UPDATE_DIR=$S/update \
  .venv/bin/python app.py
