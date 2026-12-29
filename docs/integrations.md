# Integrations

Admins connect tools on the **Systems** tab with the **+** beside the heading. Each
tool then has a window there, a light on Home, and alerts as cards in **Automation**:
green is healthy, yellow works but has an alert, red is critical, grey isn't being
checked.

A new problem is checked again a minute later, and only counts if something is still wrong.
So a restart or a moment without network doesn't alert, and a real outage alerts a minute
after the check that found it.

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

**DHCP and devices.** Its page shows the DHCP setup (on or off, address range, router, lease
time) and lists every device: first those that have an address from Pi-hole's DHCP, with
reserved ones marked, then others Pi-hole has seen. If your router hands out the addresses,
DHCP shows as off and only the second list is filled. Homebase only reads this.

**New devices.** The first check remembers every device Pi-hole already knows and
reports none. From then on each new one gets a single card: **Dismiss** it if it's
yours, accept it if you want to look into it. Only an administrator, signed in with a
password, can dismiss a card from a connected tool: dismissing stops it coming back. Phones can use a made-up MAC address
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

## Connect an Ansible server

**Homebase is the orchestrator: it doesn't do the work.** It asks your Ansible server for a job, Ansible does it with
your playbooks, and Homebase shows you the result:

| Homebase | Your Ansible server |
|---|---|
| Shows whether the server is up and how its playbooks went | Runs the playbooks, on its own schedule or when asked |
| Lets people ask for a job, read its preview and approve it | Collects the request, and only runs jobs allowed in its own `jobs.json` |
| Holds no SSH key and never signs in | Holds the keys, the inventory and the playbooks |

So you need **Ansible already set up**: installed, with an inventory, and able to reach your servers. Homebase doesn't install
or configure that. The other integrations (Pi-hole, servers, web addresses, scripts) don't need Ansible.

1. In Homebase: **Systems > +**, choose **Ansible**, enter the server's address, **Connect**.
   Homebase checks that it answers, the same way as [any other server](#watch-any-server-or-application).
2. Copy the script Homebase then shows, and paste it in a terminal on that server, as the
   user that runs the playbooks (scheduled ones too). It needs no admin rights and answers
   *Connected to Homebase*.

Every playbook that user runs is now reported, by hand or on a schedule. Your playbooks and
`ansible.cfg` stay as they are, unless `ansible.cfg` sets `callback_plugins`: then add
`~/.ansible/plugins/callback` to it.

| Problem | Severity |
|---|---|
| The server doesn't answer | critical |
| A playbook failed on a host, or couldn't reach it (one card per playbook) | high |
| A playbook you expect every day, week or month didn't run | high |
| A server waits for security updates (one card per server) | high |
| A server needs a restart, and nothing else | medium |

**Playbooks that stop running.** A scheduled playbook that no longer runs sends nothing, so it
looks fine. Open it under **Playbooks** on the server's page and choose how often it should run
beside **Alert if it doesn't run**. With two hours to spare, Homebase then adds a card when no
result came, and closes it at the next one. This is off until you choose, and only for playbooks
that have sent a result. A run with `--limit` counts, one with `--check` doesn't.

**Updates.** If a playbook runs `apt list --upgradable` on your servers (Debian, Ubuntu, Proxmox),
Homebase picks up the answer by itself and lists each server's pending updates. It also knows
about a needed restart if the playbook looks at `/run/reboot-required`. Ordinary updates are
listed without a card. The list is as fresh as that playbook's last run, and as the server's own
package lists: after installing updates, run it again to close the cards.

**Servers.** Under the windows, Systems lists every server a playbook checked for updates: how
many are waiting, how many are security updates, whether it needs a restart, and its health.
Health comes from a system in Systems with the same name as the server in Ansible, or the
same address as its `ansible_host` (say, a Pi-hole at 192.168.1.53 for the host `dns1` with
`ansible_host=192.168.1.53`). Without one it says –, or **Watch** when Ansible sent its address: that adds the server here
with one click, and **Watch all** adds every one that's missing. Such a server is followed: when it gets another address in
the inventory, Homebase checks it there. If its old address went to another watched server, only that one stays. A
server that leaves the inventory is still watched at its last address, so you hear about one that is off; press the cog on its
page, then **Delete**, when it's gone for good. Addresses come with playbook results, or within minutes from the jobs checker
(below), which sends the names and addresses in the inventory. Click a server to open its Ansible page.
If the server's `jobs.json` has a job named `maintain` (see **Jobs** below) with an input that lists the server, and no other
choice to make, each server with updates or a restart waiting gets a **Maintain** button. It asks for the preview; reading it,
approving it and following the run all happen under the table.

With two or more such servers, **Maintain all** above the table does them together: it asks for every preview, you approve them
once, and the server runs them one at a time. If one fails, those after it don't start; you can approve the rest again
within the hour. A server whose preview fails is left out. The order is the one the Ansible server lists them in
(for a group, the inventory's), with a Pi-hole (watched here, or named like one) last, so the others keep their DNS, and after
that the server Homebase itself is on (if the address you open Homebase at is that server's in the inventory), so you can follow the others. At most 25 at once.

**Proxmox.** A playbook can also send a report on your Proxmox cluster by setting the fact
`homebase_proxmox` (the shape is in [api.md](api.md), under `proxmox`): for example a read-only
playbook that reads the Proxmox API with a token the Ansible server keeps. Homebase never gets that token. The Servers table under the
windows then becomes **Proxmox**: one row per guest with its snapshots and last backup, and the
updates Ansible found for it beside them (the host whose `proxmox_vmid` in your inventory is the
guest's ID, or else the host with the guest's name; if two guests share a name, set
`proxmox_vmid`). When the names differ, the row shows both. **Next expiry** is when a snapshot
cleanup may first take one of the guest's snapshots, as the report says (`expires`). Every Ansible host without a guest of its own gets its own row. Under it are the storage pools with how much is free.
Storage under 20% free and a failed backup job are cards of the Ansible server,
which close by themselves once the next report is fine. If a run fails before it builds the
report, the last report stays. Run it on a timer, and set **Alert if it doesn't run** for it.

- The card closes when the playbook works on those hosts. After `--limit`, the other
  hosts keep their last result; a full run that works drops hosts it no longer covers.
- While the server is paused its results are kept, without cards. Resuming it brings the
  cards up to date at once: what failed or is overdue opens, what was fixed closes.
- Up to 100 playbooks per server can have a schedule, and they are always kept. Of the
  others Homebase keeps 100, dropping the ones that ran longest ago and had no problem first.
- Runs with `--check` are listed, with how much would change, but never make a card.
- Runs with `--tags`, `--skip-tags` or `--start-at-task` are listed separately.
- Only each playbook's latest result is kept.
- **Not reported:** a playbook that stops before it starts (a typo in the file) or is cancelled,
  and a run that ends while Homebase is unreachable. Ansible then shows a warning and
  carries on. If you expect that playbook (above), a missing result becomes a card, also when it
  ran while Homebase was off.

**Set up jobs in one go.** Before Homebase makes the key it asks whether to **also set up jobs**. If you tick that, it asks where
your project is on the Ansible server, which inventory and group to use, which playbook maintains a server (Homebase's own, or one of
yours and the variable it takes the server's name in) and whether it may make changes. The script it then makes checks those answers on
the server first; when one is wrong it says so and sets up no jobs.

Rather not type those? **Find them for me** gives a command to paste on the Ansible server, and the questions become lists to pick
from. It looks for folders with an `ansible.cfg` in the home folder, `/etc/ansible`, `/opt` and `/srv`, and in the folder you paste it
in. It prints what it found and sends only that: the paths of projects, inventories and playbooks, the names of groups with how many
servers they have, and the variable a playbook takes its servers from. No file contents, no server names, no passwords. It changes nothing on the server, and
its key works once, for 15 minutes. Homebase never signs in there.

The setup script adds, for the same user and without admin rights:

- two playbooks in `~/.config/homebase/playbooks/`: `check-updates.yml` looks for updates on every Debian or Ubuntu server
  and changes nothing; `maintain.yml` updates one server, restarts it if needed and checks its services. **It makes no
  backup or snapshot.** It refuses the Ansible server itself and Proxmox hosts. Homebase replaces these two with newer ones, so copy one elsewhere to change it;
- a first `jobs.json` with your answers. Unless you said it may make changes it only allows **previews**: to let Homebase maintain a
  server for real once you approve, add `"run": {}` to that job in the file. Other variables your own playbook needs go there too;
- lines in that user's crontab: the jobs checker every 2 minutes (not when a systemd timer named `homebase-jobs` does that) and
  `check-updates.yml` every morning. Their output is in the system log: `journalctl -t homebase-jobs`.

Your servers then show up under the windows with a **Maintain** button. Your project isn't changed. A `jobs.json` that is there already stays as it is (the script shows what your
answers would have made), and then only the missing checker line is added. Ansible reads `group_vars` beside the inventory or the
playbook: if yours are only beside your own playbooks, Homebase's two don't see them. Ansible must be able to `sudo` without asking for a password. To undo it, remove the
lines with `crontab -e` and delete `jobs.json`.

**Jobs.** An admin, or a user an admin gave **Automation** in User Mgmt (on top
of their role), can ask the Ansible server for a job on its page, under **Jobs**: pick one and its values, press **Ask for a preview**, and read what the playbook says it
would do (its `debug` messages) and how each host went. Homebase still never connects to the
server: a checker the setup script puts at `~/.config/homebase/homebase-jobs.py` asks every few
minutes. It offers only the jobs **you** list in `~/.config/homebase/jobs.json` on the server,
which Homebase never writes, with only the values listed there, and checks each request against
that file again before it runs it. Every job starts as a preview, with `--check`, so your
playbooks must preview in check mode (read with `check_mode: false`, stop before writing when
`ansible_check_mode`):

```json
{"project": "/home/ansible/my-project", "inventory": "inventory/hosts.ini",
 "jobs": [{"name": "snapshot", "label": "Snapshot",
           "playbook": "playbooks/proxmox/proxmox-snapshots.yml", "run": {"create": true},
           "inputs": [{"name": "vmid", "label": "Guest", "values": ["101", "102"]}]},
          {"name": "patch-preview", "label": "Patching preview", "playbook": "playbooks/update-servers.yml",
           "inputs": [{"name": "limit", "label": "Servers", "values": ["web-1", "all"], "limit": true}]}]}
```

`inventory` is optional (`-i`, inside the project); without it, the project's `ansible.cfg` decides.
Instead of a list, `values` can be `{"group": "web"}` (the names of that inventory group's hosts) or
`{"group": "web", "var": "proxmox_vmid"}` (that variable of each), so a new server is offered without
editing this file; a job left without any value isn't offered. An input is an extra variable (`-e`, passed as JSON so a value can't add a variable of its own),
or with `"limit": true` the hosts to run on. Run the checker on a timer as the user that runs
Ansible, every 2 minutes for example (`OnUnitActiveSec=2min`, with `HOME` set). It runs one job at
a time, takes the next one right after it, and stops one after 30 minutes. It takes no new job once it has run for 4 minutes (the
timer then starts it again), so if you give its service a time limit, make it 40 minutes or more; `homebase-jobs.py --dry-run` prints what it offers. A
request waits until the server takes it and can be cancelled until then; one that never finishes
shows as failed after an hour. Homebase keeps each server's newest 50.

**Progress.** A task named `step: ...` in the playbook shows up with the request as it starts, for
example `step: Install updates`. When a run restarts the server Homebase itself is on, its result
waits up to five minutes for Homebase to come back.

**Guest names.** An input called `vmid` shows each guest's name next to its ID once the server has
sent a Proxmox report. The job still gets the ID.

**Updating the scripts.** When Homebase ships a newer version of the scripts on the Ansible server,
its page says so: press the cog, then **New key**, and run the script there again. With several Homebases, a script
from an older one keeps the newer scripts that are already there and only adds its own settings.

**Approve & run.** A job with `"run"` in `jobs.json` can also run for real: open a preview that
worked and press **Approve & run**. The server then runs the same playbook with the same values,
without `--check` and with the extra variables `run` lists (`{}` for none). Without `run`, the
server refuses anything but a preview, whatever Homebase asks. A preview can be approved once,
within an hour. A run the server hasn't taken an hour after its approval never starts, nor does
one whose approver has lost the right to approve. A run is never repeated by itself: if it shows
**No result**, look at the server before you try again. The run looks at the server afresh, so if
things changed since the preview it may do something else: only give `run` to a playbook where
that's safe. A job that deletes "the oldest one", for example, may pick another. A run is also
stopped after 30 minutes, so list single servers, not large groups.

Someone with Automation stays a regular user, sees everyone's requests and can cancel waiting ones, and sees nothing else on Systems.
It's for people, never an AI: an account with API keys can't have it, and one that has it
can't get keys. API keys can't ask for jobs at all, an admin's included.

Homebase can't sign in to the server or start anything there itself. The server's key can only send
these results and take the jobs above, and only for itself. It sends names of playbooks, hosts, the task that failed
and packages to update, never other output or variables, so keep secrets out of task names. A job
Homebase asked for also sends its `debug` messages, only to that Homebase: keep secrets out of
them too (`no_log` hides one). It adds
`~/.ansible/plugins/callback/homebase.py` and, for each Homebase, a settings file named after its
address in `~/.config/homebase/ansible.d/` (with the key, readable only by that user), such as
`homebase.example.com.json`. One Ansible server can report to several Homebases, a test copy and
the real one for example: each script writes only its own file. Delete a Homebase's file to stop
reporting to it, or the plugin to stop them all. Run the script from the cog's **New key** again if
Homebase's address or certificate changes. A `~/.config/homebase/ansible.json` from an older
Homebase still works.

## Watch any server or application

Says whether a machine is on, or whether an application on it answers. **Systems > +**, choose **Server**, give it a
name and its address, and for an application its port. Several applications on one machine
are several connections. It works for anything with a fixed address: servers, a NAS, a printer.

**With a port**, something has to accept connections there. If it doesn't, the alert says
whether the machine itself is still on. This notices an application that stopped, not one
that accepts connections but shows errors.

**Without one**, Homebase knocks on ports 22 (SSH), 80 and 443 (web), 445 and 3389 (Windows) and never
signs in. Any answer counts, also "nothing here": only a machine that is on can refuse.
After three tries without any answer the machine is **down**, a critical alert that closes by
itself. So a machine whose firewall silently drops all five looks down: allow one of them for
Homebase's server. A restart that takes longer than a minute or so can still alert.

## Watch a web address

A port that opens says little about the application behind it. **Systems > +**, choose **Web address** and enter the
address you'd open in a browser, such as `http://192.168.1.20:3000/health`. Many applications have such a page just for
this. Homebase opens it, follows redirects and looks at the answer's status only:

- a normal page, or one that asks to sign in (401, 403), is **healthy**;
- no answer after three tries, or an error such as 404 or 500, is a critical alert that closes by itself.

It sends nothing and signs in nowhere, and doesn't check certificates, so one a machine made itself is fine. The address
can't hold a password, `?` or `#`. A name in it needs DNS: with an IP address you also hear about it when DNS is down.

## Let a script or scheduled job report

For anything Homebase can't look at: a backup script, a cron job, a systemd timer.

1. **Systems > +**, choose **Script or scheduled job**, give it a name and say how often it should run.
2. Paste what Homebase then shows in a terminal on the machine it runs on, as the user that runs it. It needs `curl`.
3. Put the command it answers with in front of your own, for example in a crontab:

```
30 2 * * * /home/me/.config/homebase/scripts/nightly-backup /usr/local/bin/backup.sh
```

Your command runs as before and keeps its exit code. Homebase hears that code: 0 is **healthy**, anything else is a
high alert that closes by itself the next time it works. If it doesn't report in time (a tenth more than you chose, and at least
15 minutes), that's an alert too. Homebase never hears what the script prints.

Without a shell, send the same yourself: `POST /api/integrations/report` with `{"exit_code": 0}` and the key from
the script as `Authorization: Bearer <key>`. That key can do nothing else.

## Delete one

Open it on the Systems tab and press **Delete**. Homebase forgets it with its key; cards it
made stay. A system that a script of your own reports comes back with the script's next report,
so turn that off too.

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
On another server each integration says *Enter the key again*: open it, press the cog, **Change**,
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
