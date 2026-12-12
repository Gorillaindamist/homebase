# Scanners → Homebase Automation tab

Two examples: [check_pihole.py](#watch-a-pi-hole) runs as it is; the weekly
server scan below is a template to adapt.

## Watch a Pi-hole

`check_pihole.py` checks one Pi-hole (version 6) every few minutes. Cards close
by themselves when a problem is gone.

| Problem | Severity |
|---|---|
| It doesn't answer DNS, or can't look up internet names | critical |
| Blocking is off (a pause with a timer doesn't count), or its status can't be read | high |
| Blocklists older than 14 days, or a warning in Pi-hole's diagnosis | medium |
| A device it hasn't seen before joined the network | medium |
| An update is available | low |
| These checks stopped running for 15 minutes (Homebase notices by itself) | high |

1. Pick a machine that is always on and is **not** the Pi-hole; the server Homebase
   runs on is a good choice (run it on the server itself, not in the container). Copy
   `check_pihole.py` and `report_findings.py` there, into one folder.
2. In Pi-hole, make an app password (Settings > Web interface / API). Without
   one, only DNS is checked.
3. In Homebase, as an admin: **User Mgmt** → **API keys** on your AI's account (or
   another User account) → **Add key**. Name it `pihole` and tick only **Send
   automation reports**. Don't use your own account: you aren't alerted about
   reports your own account sends.
4. Put the settings in a file only you can read (`chmod 600 pihole.env`):

   ```bash
   export HOMEBASE_URL=https://192.168.1.10:9443   # IP address, not a name: names need DNS.
                                                   # On the same server too: the certificate may not
                                                   # cover localhost
   export SSL_CERT_FILE=/path/to/homebase.crt      # only with HTTPS
   export HOMEBASE_API_KEY=hb_...                  # see below
   export PIHOLE_PASSWORD=...
   ```
5. Try it, then add it to cron:

   ```bash
   . ./pihole.env && ./check_pihole.py 192.168.1.2 --owner admin --dry-run
   ```
   ```cron
   */5 * * * *  cd /opt/pihole-check && . ./pihole.env && ./check_pihole.py 192.168.1.2 --owner admin >> check.log 2>&1
   ```

**Is it healthy?** Admins see a light for the Pi-hole on Home, under **Systems**:
green, yellow (it works, but something needs a look), red (critical) or grey (the
checks stopped). Click it for the open alerts and the Pi-hole's numbers.

**New devices.** The first run remembers every device Pi-hole already knows in
`known-devices-<host>.txt` and reports none of them, so look through that file
once. From then on each new one gets a single card with its name, address and
manufacturer: **Dismiss** it if it's yours, accept it if you want to look into it.
Devices come from Pi-hole's DHCP list and from its network table (which also has
the ones that set their own address). Phones can use a made-up MAC address that
changes now and then; such a phone shows up as new again, unless you turn off
the changing address for your own Wi-Fi. This notices devices, it doesn't block
them.

**Homebase must not depend on the Pi-hole it watches.** Phone alerts go out
through Google, Apple or Mozilla, and Homebase has to look those names up. If
its server uses the Pi-hole for DNS, the alert can't leave during an outage, and
after about 15 minutes of retries it's dropped (the bell still has it). Give the
container its own DNS server in a `docker-compose.override.yml` beside
`docker-compose.yml`, then run `docker compose up -d`:

```yaml
services:
  homebase:
    dns: [1.1.1.1, 9.9.9.9]
```

If `.env` has a `COMPOSE_FILE` line (updates from the browser set one), add
`:docker-compose.override.yml` to its end, or Docker ignores the new file.

If Homebase itself is down, nothing here can alert you.

## Weekly server scan

An optional example: send the results of a weekly server scan to Homebase,
where they land as cards in the **Automation** tab for you to review. It's a
template to adapt, not something that runs by itself. Any program that can
send JSON to `POST /api/automation/report` can do the same (see
[docs/api.md](../docs/api.md)).

```
Ansible scan playbook → facts on disk → local AI (llm-prompt.md)
  → findings JSON → report_findings.py → POST /api/automation/report
  → cards in the Automation tab (+ bell notification for the owner)
```

| File | What it is |
|---|---|
| `report_findings.py` | Sender. Standard library only; copy it to the Ansible server. |
| `llm-prompt.md` | Prompt that makes the local AI answer with findings JSON, using fixed check ids. |
| `sample-findings.json` | Example input, for trying the pipeline end to end. |

## Try it

```bash
export HOMEBASE_URL=http://<board>:8080        # with HTTPS: https://<board>:9443, and
                                               # export SSL_CERT_FILE=/path/to/homebase.crt
export HOMEBASE_API_KEY=<a key that can send automation reports>   # e.g. from ~/.config/homebase/keys.env
./report_findings.py sample-findings.json --owner admin --dry-run   # see what would be sent
./report_findings.py sample-findings.json --owner admin             # send it
./report_findings.py sample-findings.json --owner admin             # again: nothing new
```

The second run creates nothing: each finding's fingerprint (`host:check`)
already has a card. Remove one finding from the file and run again: its card
gets a "no longer reported" comment. Move a card to Done and send it again:
it reopens into the Automation tab.

## Weekly run (example cron on the Ansible server)

```cron
# Sundays 03:00: scan, have the local AI review it, send critical/high findings.
0 3 * * 0  cd /opt/homelab-scan && ansible-playbook scan.yml \
  && local-ai-review --prompt llm-prompt.md out/*.json > findings.json \
  && ./report_findings.py findings.json --owner admin >> report.log 2>&1
```

(`local-ai-review` stands for however you call the local model.) Keep the key
in an environment file readable only by the cron user, not in the crontab.

## Things to tune while testing

- **Stable check ids.** If the model names the same problem differently from
  one week to the next, you get duplicate cards. Tighten the check list in
  `llm-prompt.md`, or compute fingerprints from the scan data yourself.
- **Threshold.** `--min-severity` defaults to `high`; use `critical` for
  fewer cards, `medium` for more.
- **Reminders.** `--remind-after-days` (default 30, `0` = off).
- **Partial runs.** If a run only covers some hosts, pass `--partial`, or
  everything on the other hosts gets a "no longer reported" comment.
