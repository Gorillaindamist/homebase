# Scanners → Homebase "Needs your decision"

The weekly server scan below is a template to adapt. To watch a Pi-hole, connect
it on the Systems page instead ([docs/integrations.md](../docs/integrations.md)).

## Weekly server scan

An optional example: send the results of a weekly server scan to Homebase,
where they land as cards in the **Automation** tab for you to review. It's a
template to adapt, not something that runs by itself. Any program that can
send JSON to `POST /api/automation/report` can do the same (see
[docs/api.md](../docs/api.md)).

```
Ansible scan playbook → facts on disk → local AI (llm-prompt.md)
  → findings JSON → report_findings.py → POST /api/automation/report
  → tasks in Home's Needs your decision (+ bell notification for the owner)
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
it reopens into Home's Needs your decision.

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
