#!/usr/bin/env bash
# End-to-end check of the running kanban deployment.
set -u
cd /srv/ai-workspace/projects/kanban-docker
B=http://127.0.0.1:8080
PW=$(awk '/^password:/{print $2}' admin-credentials.txt)
CJ=$(mktemp)
trap 'rm -f "$CJ"' EXIT

echo "GET /login (public):            $(curl -s -o /dev/null -w '%{http_code}' $B/login)"

CSRF=$(curl -s -c "$CJ" $B/api/auth/csrf | python3 -c 'import sys,json; print(json.load(sys.stdin)["csrf_token"])')
echo "GET /api/auth/csrf:             ok (${CSRF:0:8}...)"

echo "GET /api/cards (unauthenticated): $(curl -s -o /dev/null -w '%{http_code}' $B/api/cards)"

# Login clears the session and returns a fresh CSRF token; capture it for the
# subsequent mutating calls (the pre-login token is no longer valid).
LOGIN_RESP=$(curl -s -b "$CJ" -c "$CJ" \
  -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' \
  -d "{\"username\":\"admin\",\"password\":\"$PW\"}" $B/api/auth/login)
echo "POST /api/auth/login:           $(echo "$LOGIN_RESP" | python3 -c 'import sys,json; print("ok" if json.load(sys.stdin).get("csrf_token") else "FAIL")')"
CSRF=$(echo "$LOGIN_RESP" | python3 -c 'import sys,json; print(json.load(sys.stdin)["csrf_token"])')

echo "GET /api/cards (empty board):   $(curl -s -b "$CJ" $B/api/cards)"

RESP=$(curl -s -b "$CJ" -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' \
  -d '{"title":"Docker deployment check","description":"Created to verify the containerized deployment end-to-end."}' \
  $B/api/cards)
ID=$(echo "$RESP" | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')
echo "POST /api/cards:                created id=$ID"

echo "PATCH /api/cards/$ID (move):    $(curl -s -b "$CJ" -X PATCH -H "X-CSRF-Token: $CSRF" \
  -H 'Content-Type: application/json' -d '{"status":"in_progress"}' $B/api/cards/$ID | \
  python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["status"])')"

echo "DELETE /api/cards/$ID:          $(curl -s -o /dev/null -w '%{http_code}' -b "$CJ" -X DELETE -H "X-CSRF-Token: $CSRF" $B/api/cards/$ID)"
echo "GET /api/cards (after delete):  $(curl -s -b "$CJ" $B/api/cards)"
