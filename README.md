# Homebase

A small, self-hosted task board for your home: everything you need to get
done, in one place, shared with the AI helpers that work on it with you.

You and your AIs each have an account. You plan and track work on a Kanban
board; your AIs create and update cards through the REST API with their own
keys. Every change is recorded under whoever made it, so you always know what
an AI did. Automated jobs, like a weekly server scan, can report findings into
an inbox for you to review.

Runs as one Python process with a SQLite file. No cloud services, no build
step.

## Features

- **Board, Table and Calendar views** with drag and drop between To Do,
  In Progress and Done.
- **Cards** with priority, start and due dates, owner, category and epic.
  Search and filter by text, owner, category and epic.
- **Epics** to group cards toward a bigger goal, with progress bars.
- **Comments and @mentions**, with a notification bell.
- **Accounts:** admins and regular users. Give each AI its own regular account.
- **API keys for AIs and scripts:** a plain REST API with Bearer keys
  ([docs/api.md](docs/api.md)).
- **Activity log** of every change (who, browser or which key, old and new
  values), with one-click **Revert**.
- **Trash and archive:** deleted cards can be restored; old Done cards are
  archived automatically and can be exported.
- **Automation inbox:** `POST /api/automation/report` turns findings from a
  script or AI into cards to review, without duplicates.
- **Server Status** for admins: size, counts, uptime and a check for new
  versions, plus **Restart app** in Docker. Optionally, an **Update now** button
  ([setup](docs/deployment.md#turn-on-update-now-optional)).
- **Optional HTTPS at no extra cost**, with a self-signed certificate Homebase
  makes itself, or your own ([setup](docs/deployment.md#turn-on-https-optional)).
- Light and dark mode, works on a phone.

## Quick start with Docker

You need Docker with the Compose plugin.

```bash
git clone https://github.com/Gorillaindamist/homebase.git
cd homebase
cp .env.example .env
python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
# Paste that output into .env as the SECRET_KEY value.

docker compose build
docker compose run --rm homebase flask --app app:create_app create-admin admin   # choose a password (12+ characters)
docker compose up -d
```

Once `docker compose ps` says `healthy`, open `http://<serverip>:8080` (or
`http://localhost:8080` on the server itself) and sign in as `admin`.
`hostname -I` on the server shows its IP.

Your data lives in a Docker volume, so rebuilding or updating the container
keeps it.

## Quick start without Docker

You need Python 3.11 or newer.

```bash
git clone https://github.com/Gorillaindamist/homebase.git
cd homebase
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # then set SECRET_KEY as above
.venv/bin/flask --app app:create_app create-admin admin
.venv/bin/python app.py
```

Open `http://<serverip>:8080` (or `http://localhost:8080` on the server
itself). The database is created in `data/homebase.db` on first start.

## Connect an AI

1. As admin, open **User Mgmt** from the profile menu and create a **User**
   account for the AI, for example `claude`.
2. Click **Create API key** and copy the key (it's shown once).
3. Have the AI send it with every request:

```bash
curl "http://<serverip>:8080/api/cards" -H "Authorization: Bearer hb_..."
```

Use `localhost` instead of `<serverip>` if the AI runs on the server itself.

Keep keys in a file only you can read (for example `~/.config/homebase/keys.env`,
mode `600`), not in an AI tool's config. The full API, written so an AI can
follow it, is in [docs/api.md](docs/api.md).

## Configuration

Settings come from environment variables or `.env` (see `.env.example`).

| Variable | Default | What it does |
|---|---|---|
| `SECRET_KEY` | none (required) | Signs sessions. 32+ random characters; changing it signs everyone out. |
| `PORT` | `8080` | Listen port |
| `HOST` | `0.0.0.0` | Bind address; `127.0.0.1` for this machine only |
| `DEBUG` | `false` | Flask debug mode. Never on a shared network. |
| `HTTPS_PORT` | empty (off) | Set to `9443` to serve HTTPS on that port, instead of HTTP on 8080, with a certificate Homebase makes itself ([details](docs/deployment.md#turn-on-https-optional)) |
| `HTTPS_HOSTS` | empty | Addresses people use to open the board, for that certificate: `192.168.1.50,homebase.local` |
| `SESSION_COOKIE_SECURE` | `false` | Only for an HTTPS reverse proxy; `HTTPS_PORT` turns it on by itself |
| `DATABASE_PATH` | `data/homebase.db` | SQLite file (Docker always uses its volume) |
| `ACTIVITY_LOG_PATH` | next to the database | Activity log file |
| `ACTIVITY_LOG_MAX_BYTES` | `20971520` | Cap for the log and its one rotated copy (20 MB) |
| `TIMEZONE` | `UTC` | Time zone for "today" on the server, for example `America/Chicago` |
| `ARCHIVE_AFTER_DAYS` | `30` | Archive Done cards unchanged this long; `0` turns it off |
| `UPDATE_REPO` | `Gorillaindamist/homebase` | GitHub repo **Check for updates** compares with; empty turns it off |
| `UI_UPDATES` | `false` | Show **Update now**. Needs the [host helper](docs/deployment.md#turn-on-update-now-optional). |

## Security

Homebase is built for a home network. By default it serves plain HTTP, so
passwords and API keys cross the network unencrypted; use a password you don't
use anywhere else. To encrypt them, set `HTTPS_PORT=9443` and `HTTPS_HOSTS` in `.env`
([details](docs/deployment.md#turn-on-https-optional)). Your browser will show a
warning the first time, because the certificate comes from your own server and
not a public authority. **Don't expose Homebase to the internet** either way:
keep it on your LAN or behind a VPN.
Sign-ins are rate-limited, and only a hash of each API key is stored. API keys
never have admin rights, even on an admin's account; those need a password
sign-in, so don't give an AI an account password.

## Documentation

| Document | For |
|---|---|
| [docs/self-hosting.md](docs/self-hosting.md) | Running it for real on a home server: install, firewall, backups, updates |
| [docs/deployment.md](docs/deployment.md) | Each deployment step in depth: updates, restore, admin password reset |
| [docs/api.md](docs/api.md) | The REST API for AIs and scripts |
| [docs/testing.md](docs/testing.md) | Running and writing the tests |
| [docs/design.md](docs/design.md) | How every feature behaves, and the original design spec |
| [scanners/](scanners/README.md) | Example: send weekly scan findings to the Automation tab |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup and how to send changes |
| [CHANGELOG.md](CHANGELOG.md) | What changed, and when |

## License

No license yet. You're welcome to view the code and run it for yourself;
ask before reusing or redistributing it.
