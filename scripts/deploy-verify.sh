#!/usr/bin/env bash
# End-to-end check of a running Homebase deployment.
#
# Usage:   scripts/deploy-verify.sh [BASE_URL]        (default http://127.0.0.1:8080)
#          With HTTPS: CURL_CA_BUNDLE=homebase.crt scripts/deploy-verify.sh https://SERVER_IP:9443
#
# Signs in as $HOMEBASE_USER (default admin; it must be an admin, to empty the trash). The password is read from
# $HOMEBASE_PASSWORD or prompted for; it is never read from a file on disk and
# never appears on a command line. Creates one test card, moves it, and
# deletes it again (then removes it from the trash), so the board is left as it was found.
set -u
B=${1:-http://127.0.0.1:8080}
export HOMEBASE_USER=${HOMEBASE_USER:-admin}
if [ -z "${HOMEBASE_PASSWORD:-}" ]; then
  read -r -s -p "Password for $HOMEBASE_USER: " HOMEBASE_PASSWORD; echo
fi
export HOMEBASE_PASSWORD
CJ=$(mktemp)
trap 'rm -f "$CJ"' EXIT

count() { python3 -c 'import sys,json; print(len(json.load(sys.stdin)), "cards")'; }

echo "GET /login (public):              $(curl -s -o /dev/null -w '%{http_code}' "$B/login")"

CSRF=$(curl -s -c "$CJ" "$B/api/auth/csrf" | python3 -c 'import sys,json; print(json.load(sys.stdin)["csrf_token"])')
echo "GET /api/auth/csrf:               ok (${CSRF:0:8}...)"

echo "GET /api/cards (unauthenticated): $(curl -s -o /dev/null -w '%{http_code}' "$B/api/cards")"

# The login body goes in on stdin, so the password is not visible in `ps`.
# Login clears the session and returns a fresh CSRF token; use that one for
# the mutating calls below (the pre-login token is no longer valid).
LOGIN_RESP=$(python3 -c 'import json,os; print(json.dumps({"username": os.environ["HOMEBASE_USER"], "password": os.environ["HOMEBASE_PASSWORD"]}))' |
  curl -s -b "$CJ" -c "$CJ" -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' -d @- "$B/api/auth/login")
CSRF=$(echo "$LOGIN_RESP" | python3 -c 'import sys,json; print(json.load(sys.stdin).get("csrf_token", ""))' 2>/dev/null)
if [ -z "$CSRF" ]; then
  echo "POST /api/auth/login:             FAIL $LOGIN_RESP"
  exit 1
fi
echo "POST /api/auth/login:             ok"

echo "GET /api/cards (before):          $(curl -s -b "$CJ" "$B/api/cards" | count)"

RESP=$(curl -s -b "$CJ" -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' \
  -d '{"title":"Deployment check","description":"Created by deploy-verify.sh; deleted again immediately."}' \
  "$B/api/cards")
ID=$(echo "$RESP" | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')
echo "POST /api/cards:                  created id=$ID"

echo "PATCH /api/cards/$ID (move):      $(curl -s -b "$CJ" -X PATCH -H "X-CSRF-Token: $CSRF" \
  -H 'Content-Type: application/json' -d '{"status":"in_progress"}' "$B/api/cards/$ID" |
  python3 -c 'import sys,json; print(json.load(sys.stdin)["status"])')"

echo "DELETE /api/cards/$ID:            $(curl -s -o /dev/null -w '%{http_code}' -b "$CJ" -X DELETE -H "X-CSRF-Token: $CSRF" "$B/api/cards/$ID")"
# Deleting moves a card to the trash; remove it for good so the check leaves no trace.
echo "DELETE /api/trash/$ID (purge):    $(curl -s -o /dev/null -w '%{http_code}' -b "$CJ" -X DELETE -H "X-CSRF-Token: $CSRF" "$B/api/trash/$ID")"
echo "GET /api/cards (after):           $(curl -s -b "$CJ" "$B/api/cards" | count)"
