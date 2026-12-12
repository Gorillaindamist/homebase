# Integrations

Admins connect tools on the **Systems** tab with the **+** beside the heading. Each
tool then has a window there, a light on Home, and alerts as cards in **Automation**:
green is healthy, yellow works but has an alert, red is critical, grey isn't being
checked. Pi-hole is the first tool.

## Connect a Pi-hole (version 6)

1. In Pi-hole: **Settings > Web interface / API > Configure app password**. Without
   one, only DNS is checked.
2. Recommended: on the same page, untick **Permit destructive actions via API** (Pi-hole
   has it on by default) and save. Homebase doesn't need it. Pi-hole then refuses to
   restart DNS or flush its logs and network table through the API, which includes the
   buttons for those in its own web page. Also leave `webserver.api.app_sudo` off, as it
   is by default, so app passwords can't change settings. The password can still pause
   blocking and edit lists: Pi-hole has no read-only ones.
3. In Homebase: **Systems > +**. Enter the Pi-hole's IP address (a name needs DNS,
   which is what you want to be warned about) and the app password.
4. Read what Homebase will and won't do with it, press **Test connection**, then **Connect**.

| Problem | Severity |
|---|---|
| It doesn't answer DNS, or can't look up internet names | critical |
| Blocking is off (a pause with a timer doesn't count), or its status can't be read | high |
| The checks stopped for three rounds, and at least 15 minutes | high |
| Blocklists older than 14 days, or a warning in Pi-hole's diagnosis | medium |
| A device it hasn't seen before joined the network | medium |
| An update is available | low |

Cards close by themselves when a problem is gone.

**New devices.** The first check remembers every device Pi-hole already knows and
reports none. From then on each new one gets a single card: **Dismiss** it if it's
yours, accept it if you want to look into it. Phones can use a made-up MAC address
that changes now and then; such a phone shows up as new again, unless you turn that
off for your own Wi-Fi. This notices devices, it doesn't block them.

**Homebase must not depend on the Pi-hole it watches.** Phone alerts go out through
Google, Apple or Mozilla, and Homebase has to look those names up. If its server uses
the Pi-hole for DNS, the alert can't leave during an outage (the bell still has it).
Give the container its own DNS server in a `docker-compose.override.yml` beside
`docker-compose.yml`, then run `docker compose up -d`:

```yaml
services:
  homebase:
    dns: [1.1.1.1, 9.9.9.9]
```

If `.env` has a `COMPOSE_FILE` line (updates from the browser set one), add
`:docker-compose.override.yml` to its end, or Docker ignores the new file. If Homebase
itself is down, nothing here can alert you.

## How it's kept apart

The checks run in a second container, `homebase-checks`, from the same image. It
starts and updates with Homebase and is limited to 128 MB of memory.

| | Web app (`homebase`) | Checks (`homebase-checks`) |
|---|---|---|
| Tools' keys | can save or replace one, can't read it | can open them |
| The board, accounts, `.env` | yes | no |
| Open port | yes | none |

They share one folder (a Docker volume) and no login: the web app leaves locked work
there, the checks leave reports. A key is locked together with the tool's address, so
changing the address elsewhere can't send the key to another machine. A report only
counts for its own integration.

What this doesn't stop: someone with root or Docker access on the server can open the
keys, and someone who controls the web app sees a key while it's being typed in. Give
each tool the most limited key it offers.

## Backups and moving

A database backup holds the integrations with their keys locked. The key that opens
them is in the volume `homebase-checks-keys` and is left out of the backup on purpose.
On another server each integration says *Enter the key again*: open it, **Change**,
and type it in.

## Troubleshooting

- **"The checks container isn't running":** `docker compose up -d` in Homebase's folder.
- **A check failed:** `docker logs homebase-checks`.
- **Without Docker:** run `python -m homebase.system.checks` beside the app, with
  `CHECKS_DIR` (the same for both; default `data/checks`) and `CHECKS_KEYS_DIR` (a
  folder of its own) set.

## Adding a tool to the code

Add a module to `homebase/tools/` and list it in its `__init__.py`, which explains what
a module has. The form and the Systems page need no changes.
