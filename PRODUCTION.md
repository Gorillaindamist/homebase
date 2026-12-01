# Production Deployment Guide

How to run the Kanban board on the home-lab production server: an internal,
LAN-only service in Docker, deployed from a tagged release in git. HTTPS is
planned (a private CA) but not part of this first rollout; see
[Phase 2: HTTPS](#phase-2-https-with-the-private-ca) for what changes then.

`deployment.md` explains each piece in more depth (environment variables,
restore, admin password recovery). This guide is the production runbook.
After a deploy, run the checks in `TESTING.md`.

---

## At a glance

```text
 Browsers on the LAN ──http :8080──┐
                                   ▼
 MCP server (one copy per AI) ──► kanbanapp container (gunicorn, 2 workers)
   run.sh claude | local-ai          │
   key from keys.prod.env            ▼
                                 Docker volume kanban_kanban-data
                                   kanban.db       (SQLite, WAL mode)
                                   activity.log    (+ .1, 20 MB cap)
```

- **One container**, restarted automatically (`restart: unless-stopped`),
  with a built-in health check.
- **All data lives in one Docker volume.** Rebuilding or replacing the
  container never touches it.
- **AIs never log in to the server.** They reach the board only through the
  MCP server, with their own regular-user API keys.
- **Releases are git tags.** The server always runs a tag, never a branch
  or a working copy.

| Setting | Production value |
|---|---|
| Install path | `/srv/kanban` (repo), compose files in `/srv/kanban/Kanbanapp` |
| Compose project name | `kanban` (pinned, so the volume is always `kanban_kanban-data`) |
| URL | `http://SERVER_IP:8080` (or a DNS name on your LAN) |
| Container name | `kanbanapp` |

---

## 1. Prepare a release

On your workstation:

```bash
cd ~/git/testground
git checkout main
git merge --no-ff f/newcode          # or merge the pull request on GitHub
(cd Kanbanapp && .venv/bin/python -m pytest -q)   # must pass
git tag -a v1.1 -m "Kanban v1.1: hardening, activity log, API key reset"
git push origin main v1.1
```

Every release that goes to production is first deployed to `ai-sandbox` and
checked there (`TESTING.md`). Tags are never moved or reused; a fix ships as
a new tag (`v1.1.1`).

---

## 2. Prepare the server (once)

**Requirements**

- Linux with **Docker Engine** and the **Compose plugin** (`docker compose version` works).
- `git` and `python3` (only used to generate the secret).
- A fixed LAN IP or DNS name.
- About 1 GB of disk for the image, plus room for backups.

**Deploy user.** Run everything as an ordinary user, for example `deploy`,
that can use Docker. Membership in the `docker` group is effectively root
on that machine, so give it only to this user. Rootless Docker avoids that,
but see the [note about the login throttle](#rootless-docker-and-the-login-throttle).

**Repository access.** If the GitHub repo is private, create a read-only
**deploy key** for the server:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/kanban_deploy -N '' -C kanban-deploy
cat ~/.ssh/kanban_deploy.pub     # add under GitHub → repo → Settings → Deploy keys (read-only)
cat >> ~/.ssh/config <<'EOF'
Host github-kanban
  HostName github.com
  User git
  IdentityFile ~/.ssh/kanban_deploy
  IdentitiesOnly yes
EOF
```

**Container log rotation.** Docker keeps container output forever by
default. Cap it in `/etc/docker/daemon.json` (merge with any existing
settings), then restart Docker:

```json
{ "log-driver": "json-file", "log-opts": { "max-size": "10m", "max-file": "3" } }
```

```bash
sudo systemctl restart docker
```

This applies to containers created afterwards, so do it before step 3.

---

## 3. First install

```bash
sudo mkdir -p /srv/kanban && sudo chown deploy: /srv/kanban
git clone github-kanban:Gorillaindamist/testground.git /srv/kanban
cd /srv/kanban/Kanbanapp
git checkout v1.1
```

**Create `.env`.** It isn't in git, and the app refuses to start without
a real `SECRET_KEY`:

```bash
cd /srv/kanban/Kanbanapp
SECRET=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')
cat > .env <<EOF
# Pins the Docker volume name to kanban_kanban-data, whatever this folder is called.
COMPOSE_PROJECT_NAME=kanban
SECRET_KEY=$SECRET
# Must stay false until the site is served over HTTPS, or sign-in breaks.
SESSION_COOKIE_SECURE=false
DEBUG=false
EOF
chmod 600 .env
unset SECRET
```

Keep `SECRET_KEY` stable: changing it signs everyone out. Store a copy in
your password manager, because restoring a backup on a new server with a
different key works but signs everyone out.

**Build, create the admin, start:**

```bash
docker compose build
docker compose run --rm kanban flask --app app:create_app create-admin admin
#   enter a strong password (12+ characters) twice; save it in your password manager
docker compose up -d
docker compose ps            # wait for "healthy"
```

Don't write the admin password to a file on the server. (The sandbox keeps
one in `admin-credentials.txt`; production doesn't.)

**Starting with data from the sandbox (optional).** A fresh, empty board is
recommended. To carry the sandbox's cards over, take a snapshot there with
`./backup.sh`, copy it over, and restore it **before** `create-admin`,
following "Restore the data" in `deployment.md`. The snapshot brings the
sandbox's accounts, passwords and API keys with it, so afterwards reset every
password and every API key from User Mgmt.

---

## 4. Restrict access on the LAN

Publishing port 8080 makes the board reachable by every device that can
reach the server. Limit it to your LAN (or a management VLAN).

> **Docker bypasses `ufw` and `firewalld` for published ports.** A `ufw deny
> 8080` rule does nothing. Filter in Docker's own `DOCKER-USER` chain instead
> (rootful Docker):

```bash
# Allow the LAN, drop everyone else. Adjust the subnet to your network.
sudo iptables -I DOCKER-USER -p tcp -m conntrack --ctorigdstport 8080 ! -s 192.168.1.0/24 -j DROP
# Make it survive reboots (Debian/Ubuntu):
sudo apt install iptables-persistent && sudo netfilter-persistent save
```

Test it from an allowed machine (the board loads) and, if you can, from a
machine outside that range (it times out).

---

## 5. Accounts and AI access

Sign in at `http://SERVER_IP:8080` as `admin`, then in **User Mgmt**:

1. Create your own everyday account if you don't want to work as `admin`.
2. Create `claude` and `local-ai` as **User** (not Admin) accounts.
3. Use **Create API key** on each, and copy each key as it's shown. It's
   displayed only once.

**Production keys are separate from sandbox keys.** Keep them in their own
file on the machine that runs the AIs, so the sandbox setup keeps working:

```bash
install -m 600 /dev/null ~/.config/kanban/keys.prod.env
cat > ~/.config/kanban/keys.prod.env <<'EOF'
# Production Kanban: one key per AI. See README.md in this folder.
KANBAN_URL=http://SERVER_IP:8080
KANBAN_CLAUDE_KEY=
KANBAN_LOCAL_AI_KEY=
EOF
# Paste each key without it touching the screen or shell history:
read -rsp 'claude key: ' k; echo; sed -i "s|^KANBAN_CLAUDE_KEY=.*|KANBAN_CLAUDE_KEY=$k|" ~/.config/kanban/keys.prod.env
read -rsp 'local-ai key: ' k; echo; sed -i "s|^KANBAN_LOCAL_AI_KEY=.*|KANBAN_LOCAL_AI_KEY=$k|" ~/.config/kanban/keys.prod.env
unset k
```

**Point the MCP server at production.** The launcher reads whichever key
file `KANBAN_KEYS_FILE` names:

```bash
# Claude Code: a second server entry next to the sandbox one
claude mcp add --scope user kanban-prod -e KANBAN_KEYS_FILE=$HOME/.config/kanban/keys.prod.env \
  -- ~/mcp/kanban/run.sh claude
```

For Qwen, in `~/.qwen/settings.json`, add an entry like the existing `kanban`
one with `"args": ["local-ai"]` and
`"env": {"KANBAN_KEYS_FILE": "/home/spencer/.config/kanban/keys.prod.env"}`.
When production becomes the main board, switch the AIs' default entry to it
and keep the sandbox entry for testing.

---

## 6. Verify

Run these from the machine that runs the AIs:

```bash
set -a; . ~/.config/kanban/keys.prod.env; set +a

# Both AI keys work (200)
for v in KANBAN_CLAUDE_KEY KANBAN_LOCAL_AI_KEY; do
  echo "$v: $(curl -s -o /dev/null -w '%{http_code}' "$KANBAN_URL/api/workflow" -H "Authorization: Bearer ${!v}")"
done
# AI keys can't reach admin endpoints (403)
curl -s -o /dev/null -w 'activity as claude: %{http_code}\n' "$KANBAN_URL/api/activity" -H "Authorization: Bearer $KANBAN_CLAUDE_KEY"
```

Then:

- `./deploy-verify.sh http://SERVER_IP:8080` from a checkout of the repo (it
  prompts for the admin password, then creates, moves and deletes one card).
- In the browser: the board loads, a new card survives a refresh, and the
  change appears under profile menu → **Activity Log**.
- Ask each AI to read the board through MCP, and check that its first change
  shows in the Activity Log under its own name.

---

## 7. Backups

`backup.sh` takes a consistent snapshot of the database while the app runs,
checks it, and keeps the newest 14 in `/srv/kanban/Kanbanapp/backups/`
(gitignored). It doesn't include the activity log, so copy that alongside.

```bash
crontab -e     # as the deploy user
```

```cron
# 03:15 nightly: database snapshot, then a copy of the activity log
15 3 * * * /srv/kanban/Kanbanapp/backup.sh >> /srv/kanban/Kanbanapp/backups/backup.log 2>&1
20 3 * * * docker cp kanbanapp:/app/data/activity.log /srv/kanban/Kanbanapp/backups/activity-$(date +\%a).log
```

The activity log copies are named by weekday, so the last seven are kept.

**Get backups off the server.** A backup on the same disk doesn't survive
that disk failing. Copy `backups/` to your NAS or backup system as part of
its normal schedule.

**Test a restore** once after setting this up, and after any major change.
Follow "Restore the data" in `deployment.md`, on the sandbox, using a
production snapshot.

---

## 8. Updating

```bash
cd /srv/kanban/Kanbanapp
./backup.sh                                   # always, before an update
git fetch --tags
git checkout v1.2
docker compose up -d --build                  # rebuilds; the volume is kept
docker compose ps                             # wait for "healthy"
```

Then repeat the checks in step 6. Schema changes are migrated automatically
on startup.

**Rolling back:**

```bash
cd /srv/kanban/Kanbanapp
git checkout v1.1
docker compose up -d --build
```

If the release you're leaving changed the database schema, also restore the
backup taken just before the update. A rollback to older code can run
against a newer schema, but don't rely on it.

---

## 9. Day-to-day operations

| Task | Command (in `/srv/kanban/Kanbanapp`) |
|---|---|
| Status and health | `docker compose ps` |
| App output (errors, sign-ins) | `docker compose logs --tail 100` |
| Who changed what | profile menu → **Activity Log**, or `docker exec kanbanapp tail -n 50 /app/data/activity.log` |
| Restart | `docker compose restart` |
| API keys on the server | `docker exec kanbanapp flask --app app:create_app list-api-keys` |
| Reset an AI's key | User Mgmt → **Reset API key**, then update `keys.prod.env` and restart that AI |
| Disable an account | User Mgmt → **Deactivate** (keeps its history; its keys stop working) |
| Lost admin password | "Reset the admin password" in `deployment.md` |

---

## 10. Security checklist

Before the first real use:

- [ ] The server runs a **tag**, and `git status` in `/srv/kanban` is clean.
- [ ] `.env` is mode `600` with a fresh `SECRET_KEY` (not the sandbox's), and
      that key is in your password manager.
- [ ] The admin password is in your password manager, not in a file on the server.
- [ ] Port 8080 is limited to the LAN with a `DOCKER-USER` rule.
- [ ] `claude` and `local-ai` are **User** accounts with production-only keys;
      no AI has an admin key.
- [ ] No API key appears in any MCP client config; the keys are only in
      `keys.prod.env` (mode `600`).
- [ ] Nightly backups run, are copied off the server, and a restore has been tested.
- [ ] Docker log rotation is set.

**Accepted for now (internal HTTP):** passwords, session cookies and API
keys cross the LAN unencrypted. Anyone who can capture LAN traffic could take
them. That's the trade-off until phase 2.

---

## Phase 2: HTTPS with the private CA

When the CA is ready:

1. **Issue a server certificate** from the CA for the board's DNS name, and
   install the CA's root certificate on every client: browsers and OS trust
   stores, and the machine that runs the MCP server.
2. **Add a reverse proxy** (Caddy or nginx) on the server that terminates TLS
   with that certificate and forwards to `127.0.0.1:8080`. Redirect HTTP to
   HTTPS.
3. **Publish the app only on localhost:** change the compose port to
   `"127.0.0.1:8080:8080"` so it can only be reached through the proxy, and
   remove the `DOCKER-USER` rule for 8080 (filter 443 at the host firewall
   instead; the proxy isn't a Docker-published port unless you run it in
   Docker).
4. **Set `SESSION_COOKIE_SECURE=true`** in `.env` and `docker compose up -d`.
5. **Trust the proxy's client-address header.** Behind a proxy, the app sees
   every visitor as the proxy, so the login throttle would treat everyone as
   one person. The app needs Flask's `ProxyFix`, enabled only when a proxy is
   present (a spoofable header otherwise). **This is a code change that hasn't
   been made yet:** add it in a release before switching to HTTPS.
6. **Add security headers at the proxy:** HSTS (start with a short
   `max-age`), and a Content-Security-Policy once it's tested against the UI.
7. **Update the AIs:** change `KANBAN_URL` in `keys.prod.env` to the
   `https://` URL. Check that the MCP server's HTTP client accepts the private
   CA (with Python clients, usually by pointing `SSL_CERT_FILE` at a bundle
   that includes the CA). Confirm with the step 6 checks.

---

## Troubleshooting

**The board is empty after an update or a move.** The container probably
started with a new, empty volume. This happens if `COMPOSE_PROJECT_NAME` is
missing from `.env` and the folder name changed. `docker volume ls` shows the
old volume; put `COMPOSE_PROJECT_NAME` back to the name in its prefix and run
`docker compose up -d`.

**The container keeps restarting.** Check `docker compose logs`. Usually
`SECRET_KEY` is missing or still the placeholder.

**Sign-in fails with no error, over plain HTTP.** `SESSION_COOKIE_SECURE`
is `true`, so the browser never sends the session cookie. Set it to `false`
until phase 2.

**HTTP 429 when signing in.** Too many wrong passwords: 5 for one username
from one address, or 20 from one address, within 15 minutes. Wait it out.

**An AI gets 401.** Its key was reset or the account was deactivated. Put the
new key in `keys.prod.env` and restart the AI.

<a id="rootless-docker-and-the-login-throttle"></a>
**Rootless Docker and the login throttle.** With rootless Docker's default
port driver, every client appears to come from the same internal address. The
login throttle then treats all clients as one, so a few wrong passwords lock
everyone out for 15 minutes. Use rootful Docker, switch rootless Docker to
`--port-driver=slirp4netns`, or wait for the HTTPS proxy with `ProxyFix`
(phase 2).
