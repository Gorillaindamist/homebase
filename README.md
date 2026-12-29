# Homebase

A small, self-hosted task board for your home: everything you need to get
done, in one place, shared with the AI helpers that work on it with you.

You and your AIs each have an account. You plan and track work from a Home
page, a task list, a board, a table and a calendar; your AIs create and update tasks through the REST API with
their own keys. Every change is recorded under whoever made it, so you always know what
an AI did. Automated jobs, like a weekly server scan, can report findings into
an inbox for you to review.

Runs as one Python process with a SQLite file. No cloud services, no build
step.

![Home in the Workshop Light theme](docs/screenshots/home.png)

| | |
|---|---|
| ![Tasks as a board, Deep Ocean theme](docs/screenshots/kanban.png) | ![Calendar, Ember theme](docs/screenshots/calendar.png) |
| ![Tasks as a table, Evergreen theme](docs/screenshots/table.png) | ![Notes, Frosted Glass theme](docs/screenshots/notes.png) |

<img src="docs/screenshots/home-phone.png" alt="Home on a phone, Workshop theme" width="260">

*Sample data, shown in six of the eight themes.*

## Features

- **Six tabs:** Home, Notes, Tasks, Collections, Calendar and (admins) Systems, plus
  Settings. A **first-run tour** shows each person around once (Settings → *Show the
  tour again*); admins get a short extra tour of User Mgmt the first time they open
  their avatar menu.
- **Home page** for each person: My day (today's tasks and reminders), decisions
  waiting on them, their open tasks and projects, tasks they watch, notes, and what
  others changed on their tasks.
- **Tasks** with a tap-to-advance circle (Not yet ○, On it ◐, Done ●), priority,
  start and due dates, owner, category and project. Shown as a list grouped by
  project, a **Board** with drag and drop, a **Table** you can sort by any column,
  and the **Attic** (archived tasks, and the trash for admins). **Select** several to
  archive or delete them together.
- **Projects** group tasks toward a bigger goal ("Redo the shed"), with progress
  bars; add tasks straight from the project.
- **Search** in the top bar finds tasks (by title, description, category, project
  or status) and notes; **Filters** narrow the task views by owner, category,
  project and date.
- **Comments and @mentions**, with a notification bell.
- **Watchers:** follow a task, or add other people, to hear about its comments,
  moves, owner and due date changes.
- **Reminders:** private, dated, optionally repeating; snooze them, set them on
  a task, or turn one into a task. The bell tells you when they, and your
  tasks, come due.
- **Notes:** sticky notes for things you might do, before they're tasks. Private
  or shared, arranged freely on a board (a plain list on a phone), set aside for
  someday, or started as a task or a project, with a once-a-month nudge about
  the ones you've left alone.
- **Collections:** the family's photos in folders, private or shared. Upload from a
  phone or computer (HEIC included); browse them in a Photos-style viewer with swipe;
  **Save to phone** through the share sheet, or download a folder or a selection as a
  zip. Originals are kept; the copies shown in Homebase carry no location. Admins
  set how much of the disk photos may use.
- **Make it yours:** put the tabs in your own order and arrange Home (saved to
  your account; the first tab is where Homebase opens), pick one of eight
  colour themes (including **Frosted Glass**, light and dark), set your avatar's
  letters and colour or upload a **profile photo** (cropped round as you watch), and
  put a photo from Collections behind your Homebase as a **wallpaper**.
- **Dashboard accounts** for a shared screen such as a kitchen tablet: the clock,
  weather, today's tasks for everyone (tap one to read it), a month **calendar** of
  dated tasks, the shared notes board and whether the network is up. Anyone can
  leave a note there, which lands in Notes for someone to pick up. Idle, it becomes
  a **photo screensaver** from the folders ticked for it; an admin can give it a
  background photo and pick its theme in User Mgmt.
- **Weather** on Home: an admin sets the town, and the forecast comes from
  Open-Meteo (free, no key; only the town leaves your network).
- **Momentum and achievements:** a Home widget with the tasks you finished
  each day this week against last week (no streaks), a trophy when you finish
  a project, and the **Hall of Accomplishments** on your Profile with your totals
  and 14 hidden achievements. All private to you.
- **Accounts:** admins, regular users and dashboards, filtered by role in User Mgmt.
  A user can also have Automation, to use the Ansible server's jobs.
  Give each AI its own regular account.
- **API keys for AIs and scripts:** several per account, each allowed only what you
  tick; a plain REST API with Bearer keys, in the app's words (`/api/tasks`,
  `/api/projects`, `/api/notes`; the older `/api/cards`, `/api/epics` and
  `/api/ideas` still work for now) ([docs/api.md](docs/api.md)).
- **Activity log** of every change (who, browser or which key, old and new
  values), with one-click **Revert**.
- **Needs your decision:** `POST /api/automation/report` turns findings from a
  script or AI into tasks waiting on Home for you to accept or dismiss, without
  duplicates.
- **Systems and integrations** for admins: a green, yellow or red light for each thing
  you run. Connect a **Pi-hole**, an **Ansible** server, or any **server or application
  port** from the Systems tab; problems become tasks that close by themselves
  ([docs/integrations.md](docs/integrations.md)). Homebase is the
  orchestrator: it asks, your Ansible server does the work, and Homebase shows the result.
  Ansible can also send a read-only
  **Proxmox** report: one table of every guest with its updates, snapshots and backups,
  plus storage, without Homebase holding a Proxmox token.
- **Homebase itself in Systems** for admins: the first tile, yellow when something
  needs attention (low disk, no recent backup, certificate expiring, push off). Its
  page shows version, uptime, backups, HTTPS, push, task counts and one disk bar
  (Photos | Homebase | Everything else | Free). **Settings → Updates** checks for new
  versions, with **Restart app** in Docker and optionally an **Update now** button
  ([setup](docs/deployment.md#turn-on-update-now-optional)).
- **Optional HTTPS at no extra cost**, with a self-signed certificate Homebase
  makes itself, or one from your own CA ([how](#turn-on-https-optional)).
- Works on a phone (a bottom bar with More, filters in a panel, sections that
  minimize) and can be added to the Home Screen for push notifications.

## Quick start with Docker

You need Linux, Docker with the Compose plugin, and git.

```bash
git clone https://github.com/Gorillaindamist/homebase.git
cd homebase
./setup.sh
```

It asks a few questions (time zone, HTTPS and, with it, phone notifications, **Update now**,
nightly backups, your admin account),
does the rest, and prints the address to open. Press Enter to accept a suggestion.

- **Run it without `sudo`**, signed in as yourself. It asks before using `sudo` for
  the few things that need it.
- **Run it again** any time to change those settings. Your data stays.
- **Backups** go to the `backups/` folder. Copy them to another machine now and
  then: they're lost if the server's disk fails.
- **To remove Homebase,** see [Uninstall](#uninstall).

<details>
<summary>Set it up by hand instead</summary>

```bash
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

</details>

Your data lives in a Docker volume, so rebuilding or updating the container
keeps it.

Without HTTPS, traffic isn't encrypted. To turn it on, see the next section.

## Turn on HTTPS (optional)

It's free and needs no domain, proxy or extra software. Run `./setup.sh` and answer
yes to HTTPS. Or add two lines to `.env` yourself, with the addresses people use to open the board (no `https://`, no port):

```bash
HTTPS_PORT=9443
HTTPS_HOSTS=192.168.1.50,homebase.local
```

then run `docker compose up -d`. Open `https://<serverip>:9443`.

> **Before you turn it on:**
> - **Your browser shows a warning the first time.** The certificate comes from
>   your own server, not a public authority. Check its fingerprint against
>   `docker compose logs`, then continue.
> - **HTTP on port 8080 turns off.** Update bookmarks, and any firewall rule that
>   limits 8080: it doesn't cover 9443.
> - **AIs and scripts need the certificate file.** Download it from **Settings →
>   HTTPS** as an admin (see [Connect an AI](#connect-an-ai)).
> - **Portainer uses 9443 too.** If you run it, choose another port, such as
>   `HTTPS_PORT=9444`.

Have your own CA? Install your certificate from **Settings → HTTPS** → **Use your own
certificate**. The bell reminds admins before a certificate expires. To go back to
HTTP, remove `HTTPS_PORT` and run `docker compose up -d`.
[Full guide](docs/deployment.md#turn-on-https-optional).

## iPhone and phone notifications (optional)

Homebase can be added to a phone's Home Screen like an app and send lock-screen
alerts: comments, changes to tasks you watch, tasks assigned to you, reminders and
due dates. No App Store app, Apple account or Mac is needed. Each Homebase sends its
own alerts through Apple's, Google's or Mozilla's push service, so the server only
needs to reach the internet. Nothing has to reach the server from outside.

1. **Give Homebase a trusted https:// address.** Phones refuse notifications from a
   site whose certificate they don't trust, and the self-signed one from
   `HTTPS_PORT` doesn't count on its own. Pick one:
   - **Homebase's own CA** (simplest at home): with `HTTPS_PORT` and `HTTPS_HOSTS`
     set, open **Settings → HTTPS → Make a certificate phones can trust** and restart.
     Each phone then installs Homebase's CA once, from
     `https://SERVER:PORT/homebase-ca.cer`, following the steps Settings → HTTPS
     shows. The CA can only vouch for the addresses in `HTTPS_HOSTS`, and renewals
     reuse it ([details](docs/deployment.md#turn-on-https-optional)).
   - **Tailscale**: `tailscale serve` gives the server a free trusted
     `https://NAME.TAILNET.ts.net` address that also works away from home.
   - **Your own domain**: put Homebase behind a reverse proxy with a Let's Encrypt
     certificate ([how](docs/self-hosting.md#https-through-a-reverse-proxy)). The
     domain can point at a home network address and use a DNS challenge, so nothing
     is exposed.
   - **A CA you already run**: sign Homebase's request from **Settings → HTTPS → Use
     your own certificate**, install it, and restart. Then install that CA on the
     iPhone as above. Limit it to Homebase's addresses with name constraints, so
     it can't vouch for other sites. Constrain host names *and* IP addresses: a
     constraint only limits its own kind, so a CA limited to IP addresses can
     still vouch for any host name.
2. **Set a contact address.** `./setup.sh` asks for one when you turn on HTTPS. Or
   set it in `.env` yourself and run `docker compose up -d`:
   ```bash
   PUSH_CONTACT=mailto:you@your-domain.org
   ```
   Or `PUSH_CONTACT=https://your-domain.org`, with nothing after the domain.
   **Why it's needed:** the push service delivers each alert for Homebase, and every
   alert carries this contact, signed by your server, so the service's operators can
   reach you if your server misbehaves (a flood of alerts, say) rather than just
   blocking it. It never appears on anyone's phone, but Apple, Google and Mozilla see
   it on every alert, so use an address you're happy for them to have and would read.
   Nobody checks that it works, but it has to look real: `localhost` and
   `example.com` ones are refused, and **Profile** says so if the address can't be
   used. You can change it at any time: phones stay subscribed, because they're tied
   to the server's key in `data/push/`, not to this address.
3. **On the iPhone (iOS 16.4 or later):** open Homebase in Safari, tap **Share →
   Add to Home Screen**, open Homebase from the new icon and sign in. Then go to
   **Profile → Phone notifications → Turn on for this device** and tap **Send test**.

Tapping an alert opens that task. Under Profile, each person picks which kinds of
alert reach their phone (moves and other changes to watched tasks start off; the
bell always keeps everything), sees their devices,
can rename or remove them, and can hide what alerts say on the lock screen. Signing
out, or an admin deactivating the account or resetting its password, stops that
account's alerts. The server's notification key is in `data/push/` and
`backup.sh` saves a copy of it with each database backup: restore it with the
database, or everyone has to turn notifications on again.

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

## Uninstall

For a Docker install, in the Homebase folder:

```bash
./uninstall.sh
```

Run it without `sudo`. It removes the app, its images and its background services,
and asks about the rest:

- **Your data** is kept unless you type `delete`. If Homebase is running, a last backup
  is made first. If you keep the data, `./setup.sh` brings everything back.
- **System settings** (lingering and the `docker` group) stay unless you say yes.
- **The Homebase folder** is deleted if you say yes, so you can start again with a
  fresh `git clone`. Your backups and `.env` are moved to `~/homebase-saved-<date>`
  first.

[What is removed, and how to come back](docs/deployment.md#uninstall).

## Connect an AI

1. As admin, open **Settings → User Mgmt** and create a **User**
   account for the AI, for example `claude`.
2. Click **API keys** → **Add key**, tick what it may do, and copy the key (it's
   shown once).
3. Have the AI send it with every request:

```bash
curl "http://<serverip>:8080/api/tasks" -H "Authorization: Bearer hb_..."
```

Use `localhost` instead of `<serverip>` if the AI runs on the server itself.

**With HTTPS on**, the AI must also be told to trust the board's certificate. In
**Settings → HTTPS**, click **Download certificate**, save the file on the machine that
runs the AI, and use the `https://` address:

```bash
curl --cacert ~/.config/homebase/homebase.crt \
  "https://<serverip>:9443/api/tasks" -H "Authorization: Bearer hb_..."
```

Don't use `curl -k`: it skips the check that the key is going to your server.
[Other clients](docs/deployment.md#turn-on-https-optional).

Keep keys in a file only you can read (for example `~/.config/homebase/keys.env`,
mode `600`), not in an AI tool's config. The full API, written so an AI can
follow it, is in [docs/api.md](docs/api.md).

## Configuration

Settings come from `.env` (see `.env.example`). In Docker, run `docker compose up -d`
after changing it. Without Docker, environment variables override it.

| Variable | Default | What it does |
|---|---|---|
| `SECRET_KEY` | none (required) | Signs sessions. 32+ random characters; changing it signs everyone out. |
| `PORT` | `8080` | HTTP port without Docker (Docker always uses 8080) |
| `HOST` | `0.0.0.0` | Bind address; `127.0.0.1` for this machine only |
| `DEBUG` | `false` | Verbose logging; without Docker, also Flask's debug mode. Never on a shared network. |
| `HTTPS_PORT` | empty (off) | Set to `9443` to serve HTTPS on that port, instead of HTTP on 8080, with a certificate Homebase makes itself ([how](#turn-on-https-optional)) |
| `HTTPS_HOSTS` | empty | Addresses people use to open the board, for that certificate: `192.168.1.50,homebase.local` |
| `SESSION_COOKIE_SECURE` | `false` | Only for an HTTPS reverse proxy; `HTTPS_PORT` turns it on by itself |
| `DATABASE_PATH` | `data/homebase.db` | SQLite file (Docker always uses its volume) |
| `ACTIVITY_LOG_PATH` | next to the database | Activity log file |
| `ACTIVITY_LOG_MAX_BYTES` | `20971520` | Cap for the log and its one rotated copy (20 MB) |
| `TIMEZONE` | `UTC` | Time zone for "today" on the server, for example `America/Chicago` |
| `ARCHIVE_AFTER_DAYS` | `30` | Archive Done tasks unchanged this long; `0` turns it off |
| `PUSH_CONTACT` | empty (off) | Turns on [phone notifications](#iphone-and-phone-notifications-optional): `mailto:you@your-domain.org` or `https://your-domain.org` (no path) |
| `PUSH_TTL` | `86400` | How long an alert waits for a phone that is off, in seconds |
| `PUSH_ENABLED` | `true` | `false` turns phone notifications off without removing `PUSH_CONTACT` |
| `HOMEBASE_SCHEDULER` | `1` | `0` turns off the background worker (due reminders on time, phone notifications) |
| `BACKUP_KEEP` | `14` | How many automatic backups `backup.sh` keeps; older ones are deleted |
| `UPDATE_REPO` | `Gorillaindamist/homebase` | GitHub repo **Check for updates** compares with; empty turns it off |
| `UI_UPDATES` | `false` | Show **Update now**. Needs the [host helper](docs/deployment.md#turn-on-update-now-optional). |
| `UPDATE_DIR` | `update/` | Folder shared with that helper. Leave it alone in Docker. |
| `COMPOSE_PROJECT_NAME` | the folder's name | Docker only: names the data volume. Changing it starts with an empty board. |

## Security

Homebase is built for a home network. By default it serves plain HTTP, so
passwords and API keys cross the network unencrypted; use a password you don't
use anywhere else. [Turn on HTTPS](#turn-on-https-optional) to encrypt them.

**Don't expose Homebase to the internet**, with or without HTTPS: keep it on your
LAN or behind a VPN.

Sign-ins are rate-limited, and only a hash of each API key is stored. API keys
never have admin rights, even on an admin's account; those need a password
sign-in, so don't give an AI an account password.

## Documentation

| Document | For |
|---|---|
| [docs/self-hosting.md](docs/self-hosting.md) | Running it for real on a home server: install, firewall, backups, updates |
| [docs/deployment.md](docs/deployment.md) | Each deployment step in depth: updates, HTTPS, restore, admin password reset, uninstall |
| [docs/api.md](docs/api.md) | The REST API for AIs and scripts |
| [docs/testing.md](docs/testing.md) | Running and writing the tests |
| [docs/design.md](docs/design.md) | How every feature behaves, and the original design spec |
| [scanners/](scanners/README.md) | Example: send weekly scan findings to Home's Needs your decision |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup and how to send changes |
| [CHANGELOG.md](CHANGELOG.md) | What changed, and when |

## License

[MIT](LICENSE). The bundled [SortableJS](https://github.com/SortableJS/Sortable) is also MIT
([its license](homebase/static/js/vendor/sortable.LICENSE.txt)). The Frosted Glass themes follow
Wessam Lauf's [Frosted Glass theme for Home Assistant](https://github.com/wessamlauf/homeassistant-frosted-glass-themes) (MIT).
