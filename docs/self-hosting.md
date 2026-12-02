# Self-hosting Homebase

How to run Homebase as a long-running service on a server in your home: an
internal, LAN-only service in Docker, deployed from git.
This setup serves plain HTTP. To encrypt it, [turn on HTTPS](deployment.md#turn-on-https-optional)
afterwards: it needs no proxy and no CA.

Just trying it out? The [README](../README.md) quick start is enough.
[deployment.md](deployment.md) explains each piece in more depth (environment
variables, restore, admin password recovery). After a deploy, run the checks in
[testing.md](testing.md).

---

## At a glance

```text
 Browsers on the LAN ──http :8080──┐
                                   ▼
 AIs (claude, local-ai) ──REST API──► homebase container (gunicorn, 2 workers)
   own key from keys.env        │
                                     ▼
                                 Docker volume homebase_homebase-data
                                   homebase.db       (SQLite, WAL mode)
                                   activity.log    (+ .1, 20 MB cap)
```

- **One container**, restarted automatically (`restart: unless-stopped`),
  with a built-in health check.
- **All data lives in one Docker volume.** Rebuilding or replacing the
  container never touches it.
- **AIs never log in to the server.** They reach the board only through the
  REST API, each with its own regular-user API key.
- **The server runs a fixed version** (a git tag), or follows `main` with
  `update.sh`. Pick one in step 1.

| Setting | Production value |
|---|---|
| Install path | `/srv/homebase` (repo checkout, compose files at its root) |
| Compose project name | `homebase` (pinned, so the volume is always `homebase_homebase-data`) |
| URL | `http://SERVER_IP:8080`, or `https://SERVER_IP:9443` with [HTTPS on](deployment.md#turn-on-https-optional) (or a DNS name on your LAN) |
| Container name | `homebase` |

---

## 1. Pick a version

**Follow `main`** if you want `./update.sh` or **Update now** to do the updates.
Skip the `git checkout v1.1` in step 3, and update with `./update.sh` in step 8.

**Or run a fixed version**, so nothing changes until you choose it. Use a release
tag if there is one (`git tag --list`; this repo has none yet), or a specific
commit. If you change
the code yourself, run the tests first (`.venv/bin/python -m pytest -q`), try
the change on a test copy, then tag it in your fork:

```bash
git tag -a v1.1 -m "My Homebase v1.1"
git push origin v1.1
```

Don't move or reuse a tag; a fix ships as a new one (`v1.1.1`). The examples
below use `v1.1`.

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

**Repository access.** The public repo clones over HTTPS with no setup. If
you run from a **private fork**, create a read-only **deploy key** for the
server, and clone `github-homebase:YOUR_USER/homebase.git` instead:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/homebase_deploy -N '' -C homebase-deploy
cat ~/.ssh/homebase_deploy.pub     # add under GitHub → repo → Settings → Deploy keys (read-only)
cat >> ~/.ssh/config <<'EOF'
Host github-homebase
  HostName github.com
  User git
  IdentityFile ~/.ssh/homebase_deploy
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
sudo mkdir -p /srv/homebase && sudo chown deploy: /srv/homebase
git clone https://github.com/Gorillaindamist/homebase.git /srv/homebase
cd /srv/homebase
git checkout v1.1            # fixed version only; skip it to follow main
```

**If you follow `main`,** run `./setup.sh` now: it does the rest of this step, and can
set up HTTPS and **Update now** too. Then go on with step 4.

**Create `.env`** by hand otherwise. It isn't in git, and the app refuses to start without
a real `SECRET_KEY`:

```bash
cd /srv/homebase
SECRET=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')
cat > .env <<EOF
# Pins the Docker volume name to homebase_homebase-data, whatever this folder is called.
COMPOSE_PROJECT_NAME=homebase
SECRET_KEY=$SECRET
# Must stay false on plain HTTP, or sign-in breaks. HTTPS_PORT turns it on by itself.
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
docker compose run --rm homebase flask --app app:create_app create-admin admin
#   enter a strong password (12+ characters) twice; save it in your password manager
docker compose up -d
docker compose ps            # wait for "healthy"
```

Don't write the admin password to a file on the server.

**Starting with data from a test copy (optional).** A fresh, empty board is
recommended. To carry cards over from another Homebase, take a snapshot there
with `./backup.sh`, copy it over, and restore it **before** `create-admin`,
following "Restore the data" in [deployment.md](deployment.md). The snapshot
brings that board's accounts, passwords and API keys with it, so afterwards
reset every password and every API key from User Mgmt.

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

With [HTTPS turned on](deployment.md#turn-on-https-optional), use 9443 in the rule
instead of 8080. A rule for 8080 alone doesn't cover it.

Test it from an allowed machine (the board loads) and, if you can, from a
machine outside that range (it times out).

---

## 5. Accounts and AI access

Sign in at `http://SERVER_IP:8080` as `admin`, then in **User Mgmt**:

1. Create your own everyday account if you don't want to work as `admin`.
2. Create one **User** (not Admin) account per AI helper, for example
   `claude` and `local-ai`.
3. Use **Create API key** on each, and copy each key as it's shown. It's
   displayed only once.

**Store the keys in one file** on the machine that runs the AIs, readable
only by you:

```bash
install -m 600 /dev/null ~/.config/homebase/keys.env
cat > ~/.config/homebase/keys.env <<'EOF'
# Homebase: one key per AI.
# With HTTPS: https://SERVER_IP:9443, plus CURL_CA_BUNDLE and SSL_CERT_FILE (see deployment.md)
HOMEBASE_URL=http://SERVER_IP:8080
HOMEBASE_CLAUDE_KEY=
HOMEBASE_LOCAL_AI_KEY=
EOF
# Paste each key without it touching the screen or shell history:
read -rsp 'claude key: ' k; echo; sed -i "s|^HOMEBASE_CLAUDE_KEY=.*|HOMEBASE_CLAUDE_KEY=$k|" ~/.config/homebase/keys.env
read -rsp 'local-ai key: ' k; echo; sed -i "s|^HOMEBASE_LOCAL_AI_KEY=.*|HOMEBASE_LOCAL_AI_KEY=$k|" ~/.config/homebase/keys.env
unset k
```

**Point the AIs at the board.** Each AI calls the REST API directly
(see [api.md](api.md)), loading its own key from `keys.env` when it runs:

```bash
set -a; . ~/.config/homebase/keys.env; set +a
curl -s "$HOMEBASE_URL/api/workflow" -H "Authorization: Bearer $HOMEBASE_CLAUDE_KEY"
```

Never paste a key into an AI client's config file.

---

## 6. Verify

Run these from the machine that runs the AIs:

```bash
set -a; . ~/.config/homebase/keys.env; set +a

# Both AI keys work (200)
for v in HOMEBASE_CLAUDE_KEY HOMEBASE_LOCAL_AI_KEY; do
  echo "$v: $(curl -s -o /dev/null -w '%{http_code}' "$HOMEBASE_URL/api/workflow" -H "Authorization: Bearer ${!v}")"
done
# AI keys can't reach admin endpoints (403)
curl -s -o /dev/null -w 'activity as claude: %{http_code}\n' "$HOMEBASE_URL/api/activity" -H "Authorization: Bearer $HOMEBASE_CLAUDE_KEY"
```

Then:

- `scripts/deploy-verify.sh http://SERVER_IP:8080` from a checkout of the repo (it
  prompts for the admin password, then creates, moves and deletes one card).
- In the browser: the board loads, a new card survives a refresh, and the
  change appears under profile menu → **Activity Log**.
- Ask each AI to read the board with its key, and check that its first change
  shows in the Activity Log under its own name.

---

## 7. Backups

`backup.sh` takes a consistent snapshot of the database while the app runs,
checks it, and keeps the newest 14 (`BACKUP_KEEP` in `.env`) in `/srv/homebase/backups/`
(gitignored). It doesn't include the activity log, so copy that alongside.

If you used `./setup.sh`, nightly backups may already be on. Then add only the second
line below, for the activity log.

```bash
crontab -e     # as the deploy user
```

```cron
# 03:15 nightly: database snapshot, then a copy of the activity log
15 3 * * * /srv/homebase/backup.sh >> /srv/homebase/backups/backup.log 2>&1
20 3 * * * docker cp homebase:/app/data/activity.log /srv/homebase/backups/activity-$(date +\%a).log
```

The activity log copies are named by weekday, so the last seven are kept.

**Get backups off the server.** A backup on the same disk doesn't survive
that disk failing. Copy `backups/` to your NAS or backup system as part of
its normal schedule.

**Test a restore** once after setting this up, and after any major change.
Follow "Restore the data" in [deployment.md](deployment.md), on a test copy,
using a snapshot from this server.

---

## 8. Updating

**Following `main`:** run `./update.sh`. It backs up, builds, checks health and
rolls back the code if the new version doesn't start
([details](deployment.md#update-with-updatesh)). Then repeat the checks in
step 6.

**On a fixed version:**

```bash
cd /srv/homebase
./backup.sh                                   # always, before an update
git fetch --tags
git checkout v1.2
docker compose up -d --build                  # rebuilds; the volume is kept
docker compose ps                             # wait for "healthy"
```

Then repeat the checks in step 6. Schema changes are migrated automatically
on startup.

`update.sh` refuses to run on a fixed version. To start following `main`, run
`git switch main` first.

**Rolling back** (fixed version):

```bash
cd /srv/homebase
git checkout v1.1
docker compose up -d --build
```

If the release you're leaving changed the database schema, also restore the
backup taken just before the update. A rollback to older code can run
against a newer schema, but don't rely on it.

---

## 9. Day-to-day operations

| Task | Command (in `/srv/homebase`) |
|---|---|
| Status and health | `docker compose ps` |
| App output (errors, sign-ins) | `docker compose logs --tail 100` |
| Who changed what | profile menu → **Activity Log**, or `docker exec homebase tail -n 50 /app/data/activity.log` |
| Restart | `docker compose restart` |
| API keys on the server | `docker exec homebase flask --app app:create_app list-api-keys` |
| Reset an AI's key | User Mgmt → **Reset API key**, then update `keys.env` and restart that AI |
| Disable an account | User Mgmt → **Deactivate** (keeps its history; deletes its API keys for good) |
| Lost admin password | "Reset the admin password" in [deployment.md](deployment.md) |
| Remove Homebase | `./uninstall.sh` (keeps your data unless you type `delete`; see [Uninstall](deployment.md#uninstall)). Remove the firewall rules from step 4 yourself |

---

## 10. Security checklist

Before the first real use:

- [ ] The server runs a **tag** or `main`, and `git status` in `/srv/homebase` is clean.
- [ ] `.env` is mode `600` with a fresh `SECRET_KEY` (not a test copy's), and
      that key is in your password manager.
- [ ] The admin password is in your password manager, not in a file on the server.
- [ ] Port 8080 (9443 with HTTPS) is limited to the LAN with a `DOCKER-USER` rule.
- [ ] Each AI has a **User** account with its own key (not reused from a test copy);
      no AI has an admin key.
- [ ] No API key appears in any AI client config; the keys are only in
      `keys.env` (mode `600`).
- [ ] Nightly backups run, are copied off the server, and a restore has been tested.
- [ ] Docker log rotation is set.

**On plain HTTP,** passwords, session cookies and API keys cross the LAN
unencrypted. Anyone who can capture LAN traffic could take them.
[Turn on HTTPS](deployment.md#turn-on-https-optional) to encrypt them.

---

## HTTPS through a reverse proxy

**You probably don't need this.** Homebase can serve HTTPS itself, with a
self-signed certificate or one from your CA
([Turn on HTTPS](deployment.md#turn-on-https-optional)). That needs no proxy and no
code change, and the login throttle keeps working. Use a proxy if you already run
one for other services. Leave `HTTPS_PORT` unset then.

1. **Issue a server certificate** from the CA for the board's DNS name, and
   install the CA's root certificate on every client: browsers and OS trust
   stores, and the machines that run the AIs.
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
7. **Update the AIs:** change `HOMEBASE_URL` in `keys.env` to the
   `https://` URL. Check that each AI's HTTP client accepts the private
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
`SECRET_KEY` is missing or still the placeholder, or a line starts with
`HTTPS can't start:` and says what to fix.

**Sign-in fails with no error, over plain HTTP.** `SESSION_COOKIE_SECURE`
is `true`, so the browser never sends the session cookie. Set it to `false`
(`HTTPS_PORT` turns it on by itself when needed).

**HTTP 429 when signing in.** Too many wrong passwords: 5 for one username
from one address, or 20 from one address, within 15 minutes. Wait it out.

**An AI gets a certificate error** (`CERTIFICATE_VERIFY_FAILED`, curl error 60). It
doesn't have the board's current certificate. Download it again from Server Status
([AIs and scripts](deployment.md#turn-on-https-optional)).

**An AI gets 401.** Its key was reset or the account was deactivated,
which deletes its keys. Activate the account if needed, create or reset its key
in User Mgmt, put the new key in `keys.env` and restart the AI.

<a id="rootless-docker-and-the-login-throttle"></a>
**Rootless Docker and the login throttle.** With rootless Docker's default
port driver, every client appears to come from the same internal address. The
login throttle then treats all clients as one, so a few wrong passwords lock
everyone out for 15 minutes. Use rootful Docker, switch rootless Docker to
`--port-driver=slirp4netns`, or use an HTTPS proxy once the app has
`ProxyFix`. Built-in HTTPS doesn't change this.
