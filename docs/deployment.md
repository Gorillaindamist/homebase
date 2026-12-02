# Deployment Guide

> **Setting up a long-running server?** Follow [self-hosting.md](self-hosting.md),
> the step-by-step runbook. This guide explains each step in depth.

Step-by-step instructions for deploying Homebase to a server as a Docker
container by hand. **Most people only need `./setup.sh`**
(see the [README](../README.md)), which does steps 2 to 5 in a clone on the server.
The steps below copy the source over with rsync. Use the same process for a
test copy and for your main board. With a git clone as the deploy folder (step 1),
`update.sh` can do later updates for you.

The application is a single Flask process (served by gunicorn) with a SQLite
database. There is no separate frontend, build step, or external service. All
state — cards, categories, and user accounts — lives in one SQLite file that
is stored on a Docker volume so it survives container and image rebuilds.

---

## Architecture at a glance

```
Browser
   |  http://SERVER:8080
   v
+--------------------------- server ---------------------------------+
|  docker compose                                                    |
|   +---------------- container: homebase -----------------+        |
|   |  gunicorn (2 workers) -> app:create_app()             |        |
|   |  Flask 3.x                                               |    |
|   |  SQLite database at /app/data/homebase.db  <--- named vol |    |
|   +----------------------------------------------------------+    |
|   named volume: <project>_homebase-data   (persistent)             |
+--------------------------------------------------------------------+
```

- **One container**, one published port (`8080`, or `HTTPS_PORT`).
- **One named volume** holds the database; rebuilding or replacing the
  container never touches it.
- Keep `.env` (which holds `SECRET_KEY`) and any separately saved credentials
  outside the image with `600` permissions.

---

## Prerequisites

On the **target server**:

- Linux with **Docker Engine** and the **Docker Compose v2** plugin
  (rootful, or rootless — both work; see Troubleshooting).
- Outbound network access to pull `python:3.14-slim` on the first build.
- A non-root user you can `ssh` in as (the examples use a user named
  `deploy`; substitute your own).

On the **machine holding the source** (can be the same box):

- `rsync` and `ssh` access to the server.

That's it. No database server, no web server, no build tooling is required —
the Python image ships everything.

---

## 0. Choose a deployment directory

Pick a stable home for the deployment. The directory name becomes the Docker
Compose **project name**, which is used to name the container and the volume.
Keep it short and constant — changing it later would orphan the existing
volume.

```
DEPLOY_DIR=/opt/homebase        # example; or /srv/homebase, ~/homebase, ...
```

> For example, `/opt/homebase` gives project `homebase`, container `homebase`,
> and volume `homebase_homebase-data`.

---

## 1. Copy the source to the server

**With git** (needed for `update.sh` and **Update now**), on the server:

```bash
git clone https://github.com/Gorillaindamist/homebase.git "$DEPLOY_DIR"
```

**Or with rsync**, from the machine that has the repository:

```bash
rsync -avz -e ssh \
  --exclude='.venv' \
  --exclude='.git' \
  --exclude='__pycache__' \
  --exclude='.pytest_cache' \
  --exclude='data/' \
  --exclude='*.pyc' \
  --exclude='.env' --exclude='backups/' --exclude='update/' --exclude='homelab/' \
  ./ deploy@SERVER:$DEPLOY_DIR/        # run from the repo root
git describe --always --dirty --abbrev=40 --exclude='*' | ssh deploy@SERVER "cat > $DEPLOY_DIR/COMMIT"   # for Server Status
```

The exclusions keep the host virtualenv, VCS metadata, local caches, and any
local database or secrets out of the deployment. (`.env` is excluded here and
created fresh on the server in step 2, so a local secret is never copied.)

---

## 2. Configure the environment

Create the `.env` file on the server. `SECRET_KEY` is **required** — the app
refuses to start without a real one — and it must be stable across restarts
(changing it signs every user out).

```bash
cd "$DEPLOY_DIR"

SECRET=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')
cat > .env <<EOF
PORT=8080
HOST=0.0.0.0
DEBUG=false
SECRET_KEY=$SECRET
SESSION_COOKIE_SECURE=false
EOF

chmod 600 .env
```

### Environment variables

| Variable | Purpose | Default |
|---|---|---|
| `SECRET_KEY` | **Required.** Signs session cookies. Must be random and stable. | — |
| `HTTPS_PORT` | Set to `9443` to serve HTTPS on that port instead of HTTP on 8080, see [Turn on HTTPS](#turn-on-https-optional). | (empty: off) |
| `HTTPS_HOSTS` | Addresses people use to open the board, separated by commas, for the self-signed certificate and signing requests. | (empty) |
| `SESSION_COOKIE_SECURE` | `true` = only send the session cookie over HTTPS. Set it for an HTTPS reverse proxy; `HTTPS_PORT` turns it on by itself. | `false` |
| `DEBUG` | Enables verbose (DEBUG-level) logging. | `false` |
| `PORT` | App port (used by the dev server). In Docker the container listens on `8080`, or on `HTTPS_PORT` when set. | `8080` |
| `HOST` | Bind address (dev server). In Docker the container binds `0.0.0.0`. | `0.0.0.0` |
| `DATABASE_PATH` | SQLite file location. **Overridden by compose** to `/app/data/homebase.db`. | `data/homebase.db` |
| `ACTIVITY_LOG_PATH` | Activity log file. Empty means `activity.log` next to the database, which in Docker is on the volume. | (empty) |
| `ACTIVITY_LOG_MAX_BYTES` | Cap for `activity.log` plus its one rotated copy, together. | `20971520` (20 MB) |
| `TIMEZONE` | IANA time zone for "today" on the server, e.g. the start date filled in when a card moves to In Progress. | `UTC` |
| `ARCHIVE_AFTER_DAYS` | Done cards unchanged this many days are archived automatically; `0` turns it off. | `30` |
| `BACKUP_KEEP` | How many automatic backups `backup.sh` keeps. | `14` |
| `UPDATE_REPO` | GitHub `owner/name` that Server Status → **Check for updates** compares with. Empty turns it off. | `Gorillaindamist/homebase` |
| `UI_UPDATES` | `true` = admins get **Update now** in Server Status. Needs the host helper, see [Turn on Update now](#turn-on-update-now-optional). | `false` |

> `DATABASE_PATH` is set explicitly in `docker-compose.yml` so the database
> always lands on the volume, no matter what `.env` says.

---

## 3. Build the image

```bash
cd "$DEPLOY_DIR"
docker compose build
```

This pulls `python:3.14-slim`, installs `requirements.txt` into a cached
layer, copies the app, and creates a non-root `appuser`. The first build is
slow (base image download); later builds only re-run the layers that changed.

> The `Dockerfile` lives at `docker/Dockerfile`. `docker-compose.yml` points
> at it via its `build` section (context = deploy dir, `dockerfile:
> docker/Dockerfile`), so `docker compose build` from the deploy directory
> works as shown.

---

## 4. Create the initial administrator

The app ships with no default account. Create the first administrator before
starting the service, using a password of at least 12 characters:

```bash
cd "$DEPLOY_DIR"
docker compose run --rm homebase flask --app app:create_app create-admin admin
```

Enter the password twice when prompted. The command only works while the
users table is empty; existing accounts and passwords are preserved. If you
lose access later, see **Reset the admin password** below.

---

## 5. Start the service

```bash
cd "$DEPLOY_DIR"
docker compose up -d
```

Confirm it is healthy:

```bash
docker compose ps          # STATUS should reach "healthy"
docker compose logs --tail 20
```

The `restart: unless-stopped` policy means the container comes back on its
own after a reboot or a crash.

---

## 6. Verify

From the server (quick smoke test):

```bash
curl -fsS http://127.0.0.1:8080/login -o /dev/null -w 'login page: %{http_code}\n'
```

From any machine on the same network, open:

```
http://SERVER_IP:8080
```

(With [HTTPS on](#turn-on-https-optional), both use `https://` and port 9443, and
the `curl` needs `-k` or the certificate.)

Sign in with the admin credentials from step 4, then confirm the board loads
and that creating a card survives a page refresh.

---

## Day-2 operations

All of these run from the deployment directory on the server (`cd "$DEPLOY_DIR"`).

### View logs

```bash
docker compose logs --tail 50        # recent output
docker compose logs -f               # follow

# activity log: who changed which card, with old -> new values
docker exec homebase tail -n 50 /app/data/activity.log
```

Admins can also read the activity log in the app: profile menu → **Activity Log**.

### Update / redeploy

Push new source, then rebuild and recreate the container. The volume (and thus
all data) is untouched.

```bash
# from the source machine:
rsync -avz -e ssh --exclude='.venv' --exclude='.git' --exclude='__pycache__' \
  --exclude='.pytest_cache' --exclude='data/' --exclude='*.pyc' --exclude='.env' --exclude='backups/' --exclude='update/' --exclude='homelab/' \
  ./ deploy@SERVER:$DEPLOY_DIR/        # from the repo root
git describe --always --dirty --abbrev=40 --exclude='*' | ssh deploy@SERVER "cat > $DEPLOY_DIR/COMMIT"   # for Server Status

# on the server:
cd "$DEPLOY_DIR"
docker compose build
docker compose up -d        # recreates the container with the new image
```

> If a new release changes the database schema, the app migrates it
> automatically at startup (idempotent `ALTER TABLE` additions), so no manual
> migration step is needed. Back up first (below) as a safety net.

### Update with `update.sh`

If the deploy folder is a git clone of this repo on `main`, `./update.sh` does
the whole update:

1. Refuses if the clone isn't on `main` or has uncommitted
   changes or extra files (the message names them).
2. Downloads `main` (fast-forward only) and backs up the database.
3. Keeps the running image under the tag `rollback`, builds the new version and
   restarts Homebase.
4. Waits for the container to be healthy. If it isn't, it puts the previous
   image and commit back.

The result is in `update/status/status.json`.

**Testing a branch:** `git fetch && git switch BRANCH && docker compose up -d --build`.
`update.sh` refuses until you go back with `git switch main`; then run it to
get the latest `main`.

**The database is never rolled back automatically**, because that would lose
anything entered since the backup. If the old version has trouble after a
rollback, restore the backup named in the message (see "Restore the data").

**Manual recovery**, if the rollback failed too:

```bash
cd "$DEPLOY_DIR"
docker compose logs --tail 50
git log --oneline -5                    # find the last commit that worked
git reset --hard COMMIT                 # discards uncommitted changes in the clone
docker compose up -d --build
```

### Start updates from a request file (optional)

`./setup.sh` does all of this if you answer yes to **Update now**. By hand:

`scripts/install-updater.sh` (without `sudo`) installs a systemd user unit that runs `update.sh` when
`update/request/requested` appears. Run it as the user that runs Docker for
Homebase. Then add this to `.env` and run `docker compose up -d`:

```bash
COMPOSE_FILE=docker-compose.yml:docker-compose.updates.yml
```

- The container can write to `update/request` and only read `update/status`. It
  never gets the Docker socket, and the request file's contents are never read.
- Try it by hand: `touch update/request/requested`, then
  `journalctl --user -u homebase-update -f`.
- Lingering must be on (`sudo loginctl enable-linger USER`), or it only works
  while that user is signed in.
- If it stops reacting, check `systemctl --user status homebase-update.path`,
  then `systemctl --user reset-failed 'homebase-update.*'` and
  `systemctl --user restart homebase-update.path`.
- Don't use `sudo` for `git`, `docker compose` or the scripts in this folder: files
  that end up owned by root break updates. To fix it: `sudo chown -R "$USER": .`
- `scripts/install-updater.sh --remove` takes it away.

### Turn on Update now (optional)

With the helper above working, add `UI_UPDATES=true` to `.env` and run
`docker compose up -d`. Remove the line and run it again to turn it off.

**Before you turn it on:**

- Anything merged to `main` becomes installable with one click. Protect `main`
  on GitHub (pull requests and passing checks required, an empty bypass list)
  and turn on two-factor authentication.
- On plain HTTP, someone on the network could take over an admin's session and
  press the button. They can only install what is already on `main`, but **keep
  it off in production until the board is served over HTTPS**
  ([turn it on](#turn-on-https-optional)).
- Check what the container can reach. Expect the data volume,
  `update/request`, and `update/status` with `false` (read-only), and no
  `docker.sock`:
  `docker inspect -f '{{range .Mounts}}{{.Destination}} {{.RW}}{{println}}{{end}}' homebase`

### Turn on HTTPS (optional)

Homebase can make its own certificate. It's free and needs no domain, proxy or
extra software. Run `./setup.sh` again and answer yes to HTTPS, or add this to `.env`, with the addresses people use to open the
board (no `https://`, no port):

```bash
HTTPS_PORT=9443
HTTPS_HOSTS=192.168.1.50,homebase.local
```

Then run `docker compose up -d` and open `https://192.168.1.50:9443`. HTTP on
port 8080 is turned off, so update bookmarks and any firewall rule for 8080.
Everyone signs in again.

**If 9443 is taken** (Portainer uses it too), choose another free port above
1024, such as `HTTPS_PORT=9444`.

**The browser warning.** The certificate comes from your server, not a public
authority, so each browser warns the first time (some ask again later). To be
sure you're talking to your own server, compare the SHA-256 fingerprint in the
browser's certificate details with the one in `docker compose logs`, then
continue. This keeps others on the network from reading the traffic. If people
click through without checking, it doesn't stop someone who actively
impersonates the server.

**AIs and scripts** refuse the certificate until they're told to trust it. As an
admin, open **Server Status** → **Download certificate**, and save `homebase.crt`
on the machine that runs them, for example in `~/.config/homebase/`. It isn't
secret; the `.key` file is, and it can't be downloaded. Without a browser:
`docker cp homebase:/app/data/https/homebase.crt .`

| Client | How |
|---|---|
| `HOMEBASE_URL` | change it to `https://SERVER_IP:9443` |
| curl, `deploy-verify.sh` | `export CURL_CA_BUNDLE=/path/to/homebase.crt`, or `curl --cacert` |
| Python (`report_findings.py`) | `export SSL_CERT_FILE=/path/to/homebase.crt` |

Set these only for the Homebase calls: they replace the usual list of trusted
certificates. Don't use `curl -k`; it turns the check off.

**Renewal.** The self-signed certificate lasts 825 days. It is renewed only when
the app starts with less than 30 days left, never while it's running, because
browsers then warn again and AIs need the new file. The bell reminds admins 30 and
7 days before it expires; **Restart app** renews it when it suits you. Changing
`HTTPS_HOSTS` (and running `docker compose up -d`) also makes a new one.

**Your own certificate** (for example from your own CA) can replace the
self-signed one. With HTTPS on, open **Server Status** → **Use your own
certificate** as an admin, then either:

- **Signing request (recommended):** download it, have your CA sign it, and
  install the certificate you get back. The private key never leaves the server.
  The request asks for the names in `HTTPS_HOSTS`; check that your CA keeps them
  (subject alternative names), because some drop them by default.
- **Certificate and key:** choose both files. The key must have no password.

Files must be PEM (Base-64). Put any intermediate certificates after the server's
own in the certificate file. Add your **CA certificate** too if AIs or scripts use
the board: admins can then download it from Server Status for them to trust, and
it stays the same when you renew. Python 3.13 and newer refuse a CA made without a key usage; if you make one with
`openssl req -x509`, add `-addext keyUsage=critical,keyCertSign,cRLSign`.

Homebase checks that the key matches, that the certificate hasn't expired and is
valid for the address you're using, and that the CA signed it. Otherwise nothing
changes. **Restart app** puts the new certificate to use.

Homebase can't renew your certificate. Server Status shows when it expires, with
a warning in the last 30 days, and admins get the same bell notifications. Renew by
making a new request. **Use the self-signed one** deletes yours and goes back.

**Backups.** `backup.sh` doesn't copy certificates or keys. After moving to a new
server, the self-signed certificate is made again (AIs need the new file), and your
own must be installed again.

Without the browser (or if a bad certificate locks you out), on the server:

```bash
docker cp my.crt homebase:/app/data/https/own.crt      # include any intermediate certificates
docker cp my.key homebase:/app/data/https/own.key
docker cp my-ca.crt homebase:/app/data/https/own-ca.crt   # optional, for AIs
docker exec -u 0 homebase sh -c 'cd /app/data/https && chown appuser:appuser own* && chmod 600 own.key'
docker compose restart

docker exec homebase sh -c 'rm -f /app/data/https/own*'   # back to self-signed
docker compose restart
```

If the container keeps restarting, `docker exec` doesn't work. Use
`docker compose run --rm homebase sh -c 'rm -f /app/data/https/own*'` instead.

**Turn it off:** remove `HTTPS_PORT` and run `docker compose up -d`. The board is
back on `http://SERVER_IP:8080`.

**If the container keeps restarting**, `docker compose logs` says what's wrong,
for example a typo in `HTTPS_HOSTS`.

### Stop / start

```bash
docker compose stop          # stop, keep the container
docker compose start         # start it again
docker compose down          # stop and remove the container (volume survives)
```

### Back up the data

The database runs in SQLite WAL mode, so recent writes can sit in
`homebase.db-wal` beside the main file: a plain `docker cp` of `homebase.db` is
**not** a safe backup. Use `backup.sh`, which takes a consistent snapshot
with SQLite's backup API while the app is running, checks its integrity,
saves it as `backups/homebase-auto-<TS>.db`, and keeps the newest 14.
To change that, set `BACKUP_KEEP=30` in `.env`, or answer the question in `./setup.sh`.
It counts backups, not days: updates and `setup.sh` make one too. Lowering it deletes
the extra ones at the next backup. Other files in `backups/` are never pruned.

`backup.sh` saves the database only. Purge exports (the record of archived
cards deleted from the Archive tab) are in `archive-exports/` on the same
volume; copy them off the server too if you want to keep them long term:
`docker cp homebase:/app/data/archive-exports backups/`.
The activity log is on the same volume
and survives redeploys, but isn't in these backups. To keep a copy:
`docker cp homebase:/app/data/activity.log backups/activity-$(date +%Y%m%d).log`.

```bash
cd "$DEPLOY_DIR"
./backup.sh
ls -l backups/
```

**Every night:** answer yes in `./setup.sh`, or run `scripts/install-backups.sh` (without
`sudo`). A systemd timer runs `backup.sh` at 03:15, or when the machine is back on.

```bash
systemctl --user list-timers homebase-backup.timer     # when it runs next
journalctl --user -u homebase-backup                   # how it went
scripts/install-backups.sh --remove                          # turn it off; backups stay
```

Nothing notifies you if a backup fails, so check the folder now and then.

Without systemd, use cron instead, not both (`crontab -e` as the deploy user):

```cron
15 3 * * * /opt/homebase/backup.sh >> /opt/homebase/backups/backup.log 2>&1
```

### Restore the data

Point a one-off container at the **same named volume** and copy the backup in,
with the app stopped:

```bash
cd "$DEPLOY_DIR"
docker compose down
IMG=$(docker compose config --images homebase)
docker volume ls -q | grep homebase-data     # should list one volume
VOL=homebase_homebase-data                   # set it to that name
docker run --rm --user 0 \
  -v "$VOL":/data \
  -v "$PWD/backups":/backup:ro \
  --entrypoint sh "$IMG" -c \
  'cp /backup/homebase-auto-<TS>.db /data/restore.tmp && chown appuser:appuser /data/restore.tmp &&
   rm -f /data/homebase.db-wal /data/homebase.db-shm && mv /data/restore.tmp /data/homebase.db'
docker compose up -d
```

Removing `homebase.db-wal` and `homebase.db-shm` matters: left in place, SQLite
would replay the old WAL file on top of the restored database. `--user 0` is
needed because backups are readable only by the user who made them; the
`chown` gives the restored file back to the app. If the copy fails, the current
database is left as it was.

### Reset the admin password (lost access)

If you no longer have a working admin login, update the stored password hash
directly (all other data is preserved):

```bash
cd "$DEPLOY_DIR"
NEWPW='pick-a-strong-password'
docker compose run --rm --no-TTY -e NEWPW="$NEWPW" --entrypoint python homebase - <<'PY'
import os, sqlite3
from werkzeug.security import generate_password_hash
conn = sqlite3.connect(os.environ['DATABASE_PATH'])
conn.execute(
    "UPDATE users SET password_hash = ?, session_version = session_version + 1 "
    "WHERE username = 'admin'",
    (generate_password_hash(os.environ['NEWPW']),),
)
conn.commit()
print("Password reset for 'admin'. Existing sessions invalidated.")
PY
```

> Bumping `session_version` signs out any existing sessions for that account,
> matching the app's own behavior on a password change.

### Uninstall

In the Homebase folder, without `sudo`:

```bash
./uninstall.sh
```

It asks whether to continue, then about your data:

- **Press Enter** to keep the Docker volume. `./setup.sh` in the same folder brings
  everything back. Keep `.env`: it has the `SECRET_KEY` and the name of the volume.
- **Type `delete`** to delete it. If Homebase is running, a last backup goes to
  `backups/` first: the database, the activity log and purge exports. If that fails,
  nothing is removed. If Homebase isn't running, **no backup is made**, so start it
  first if you want one.

Any other answer changes nothing.

| What | What happens to it |
|---|---|
| Container, its network, the app's images | Removed |
| Update helper and nightly backups (systemd), and what they left in your home folder | Removed |
| `update/` folder | Removed |
| Data volume: cards, accounts, API keys, activity log, HTTPS certificates | **Kept**, unless you type `delete` |
| Lingering, `docker` group membership | Asks if they're on; kept unless you say yes. Not asked with rootless Docker |
| The Homebase folder, with `.env` and `backups/` | Kept. If you delete the data, it prints the command to delete the folder |
| A crontab line for this folder | Kept, but it tells you |
| Docker, its build cache and base image, firewall rules | Kept |

**HTTPS certificates and keys aren't in the last backup.** If you installed one from
your own CA, keep your own copy. A new self-signed certificate is a different one, so
AIs and browsers that trusted the old one need the new one.

**To come back after deleting the data:** run `./setup.sh` (in a new clone if you
deleted the folder, with your backup copied into `backups/`) and create any admin
account. Then follow [Restore the data](#restore-the-data). The accounts and API keys
from the backup replace the new ones.

**On other machines,** remove what pointed to the board: the AIs' `keys.env`, and the
certificate if you added it to a browser or system.

### Reset the whole board (wipe all data)

This deletes the volume — **irreversible** unless you have a backup — and then
you re-run the step 4 admin creation on the fresh database:

```bash
cd "$DEPLOY_DIR"
docker compose down
VOL=$(docker volume ls -q | grep homebase-data)
docker volume rm "$VOL"
docker compose up -d
# now create a new admin (users table is empty again):
#   ... step 4 command ...
```

A wipe also deletes the AI accounts, their API keys and the activity log. Sign
in, recreate the `claude` and `local-ai` regular-user accounts in User Mgmt,
use **Create API key** for each, and put the new keys in
`~/.config/homebase/keys.env` on the machine that runs the AIs.

### Upgrading from a Kanban-named install

Before December 2026 the project was called Kanban, and so were its Docker
names: service `kanban`, container `kanbanapp`, volume `<project>_kanban-data`,
and database file `kanban.db`. The new compose file uses `homebase` names, so
a plain update would start on a new, empty volume. Copy the data over once:

```bash
cd "$DEPLOY_DIR"
./backup.sh                         # with the old version still running
docker compose down                 # no -v: the old volume stays as a fallback
OLD=$(docker volume ls -q | grep '_kanban-data$')
# Copy in the new source (step 1 / "Update / redeploy"), then:
echo COMPOSE_PROJECT_NAME=homebase >> .env
docker compose build
NEW=homebase_homebase-data          # <COMPOSE_PROJECT_NAME>_homebase-data
docker volume create "$NEW"
docker run --rm --user 0 -v "$OLD":/from:ro -v "$NEW":/to --entrypoint sh \
  "$(docker compose config --images homebase)" \
  -c 'cp -a /from/. /to/ && chown -R appuser:appuser /to'
docker compose up -d
```

Pre-filling the volume skips Docker's usual copy of the image's folder
permissions, hence the `chown`.

On first start, the app renames `kanban.db` (and its `-wal`/`-shm` files) to
`homebase.db`. Check your cards are there, then remove the old volume with
`docker volume rm "$OLD"`. Old `kanban-auto-*.db` backups are pruned
together with the new `homebase-auto-*.db` ones.

Scripts and keys files that used `KANBAN_URL`, `KANBAN_API_KEY`,
`KANBAN_USER` or `KANBAN_PASSWORD` now use `HOMEBASE_*`. Existing API keys
(starting with `kb_`) keep working; new keys start with `hb_`.

### Change the published port

With HTTPS, set `HTTPS_PORT` instead. With plain HTTP, the container always
listens on `8080` internally. To expose it on a different host port, replace the
mapping in `docker-compose.yml`:

```yaml
    ports:
      - "9000:8080"        # host:9000 -> container:8080
```

then `docker compose up -d`. In a git clone this is an uncommitted change, so
`update.sh` and **Update now** refuse to run until you undo it
(`git checkout docker-compose.yml`). With this mapping, `HTTPS_PORT` doesn't work.

---

## Production hardening checklist

The app is fine for a trusted LAN. Before exposing it beyond a trusted
network, work through this:

- [ ] **Serve over HTTPS:** [turn it on in Homebase](#turn-on-https-optional), or use a
      reverse proxy (nginx/Caddy/Traefik) in front of the container.
- [ ] With a reverse proxy, set `SESSION_COOKIE_SECURE=true` in `.env` and recreate
      the container. (`HTTPS_PORT` does this by itself; leave it unset behind a proxy.)
- [ ] **Rate limiting** at the proxy for general traffic. The app throttles
      sign-ins itself (5 failures per username per client IP, or 20 per IP,
      within 15 minutes → HTTP 429), keyed on the client IP, so behind a
      proxy it must see the real client address (`ProxyFix`), or every user
      shares the proxy's IP.
- [ ] Restrict access by source IP if the server is internet-facing.
- [ ] Keep `.env` and any credential files at `600` and **never commit them**.
- [ ] Take regular backups (step "Back up the data") and test a restore.
- [ ] Protect against losing **all** admin access — if every admin is locked
      out, recovery requires the offline database procedure above.

---

## Troubleshooting

**`permission denied while trying to connect to the docker socket`**
The user isn't allowed to talk to Docker. Either add them to the `docker`
group (`sudo usermod -aG docker <user>`, then re-login) or use rootless
Docker (start `dockerd-rootless` so the socket lives in the user's runtime
dir).

**App refuses to start: `Set SECRET_KEY to a random secret...`**
`.env` is missing, unreadable by the container, or `SECRET_KEY` is still the
placeholder. Fix `.env` (step 2) and `docker compose up -d` again.

**`create-admin` says `Users already exist`**
The database already has accounts, so the first-admin command is (by design)
no longer available. Manage accounts in the UI, or use the password-reset
procedure above if you've lost access.

**Manual API testing returns `403 Invalid CSRF token`**
Expected. `POST /api/auth/login` clears the session and returns a **fresh**
CSRF token; you must use the token from the *login response* for subsequent
mutating calls, not the one fetched before login. (GET endpoints are exempt.)

**Port already in use / `bind: address already in use`**
Something else is on host port `8080`, or on `HTTPS_PORT` (Portainer uses 9443):
choose another `HTTPS_PORT`. For 8080, change the published port (see "Change
the published port") or stop the other service.

**Container restarts repeatedly**
Check `docker compose logs`. The usual causes are a missing/invalid
`SECRET_KEY`, a corrupt database file (restore from backup), and a line starting
with `HTTPS can't start:`, which says what to fix.

**The board stopped opening after turning on HTTPS**
Use `https://` and port 9443; `http://...:8080` is off. Check the firewall allows 9443.

---

## Quick reference

```bash
# --- one-time setup (server) -------------------------------------------
rsync ... ./ deploy@SERVER:$DEPLOY_DIR/                # step 1, from the repo root
# create .env with a real SECRET_KEY (step 2)
cd $DEPLOY_DIR
docker compose build                                    # step 3
docker compose run --rm homebase flask --app app:create_app create-admin admin # step 4
docker compose up -d                                    # step 5

# --- everyday -----------------------------------------------------------
docker compose logs -f
./update.sh                                             # update a git clone on main
docker compose build && docker compose up -d            # deploy copied source
./backup.sh                                             # backup (WAL-safe)
scripts/deploy-verify.sh                                      # smoke test (prompts for password)
docker compose down && docker compose up -d             # clean restart
./uninstall.sh                                          # remove Homebase (asks about your data)
```
