"""An Ansible server: is it up, and how did its playbooks go?

Homebase never signs in to it. Whether it's up is seen from outside; the results
are sent by the server itself, by ansible_callback.py in Ansible's plugin folder,
with a key that can do nothing else (see features/playbooks.py).
"""

import json
from pathlib import Path

from homebase.tools import server
from homebase.tools.ansible_callback import VERSION

NAME = "Ansible"
SOURCES = ("ansible",)
RUNS = "ansible-runs"
REPORTS = None
ADDRESS = "host"
WILL = ("Check that the server answers on your network, without signing in",
        "Receive the result of each playbook it runs: the playbook's name, its hosts with their addresses, and the task that failed",
        "Receive which updates a server waits for, from playbooks that run “apt list --upgradable”",
        "Receive the names and addresses in its inventory, if you let it take jobs, so you can watch those servers too",
        "Receive a Proxmox report (guests, snapshots, storage, backups) from a playbook that makes one")
WONT = ("Sign in to the server or to the machines it manages",
        "Start or change playbooks",
        "Receive other task output, variables or passwords")
SECRET = SECRET_HELP = ""
PLAYBOOKS = ("check-updates.yml", "maintain.yml")


def run(address: str, secret: str, folder: Path) -> tuple:
    """One round of checks; see homebase/tools/__init__.py."""
    up = server.is_up(server.probe(address))
    findings = [] if up else [{
        "fingerprint": "up", "severity": "critical", "title": f"[{address}] The Ansible server can't be reached",
        "description": "No answer after several tries. Scheduled playbooks may not be running.\n\n"
                       "Check that the machine is on and connected, and that its firewall lets Homebase's server "
                       "reach port 22."}]
    return {"ansible": {"findings": findings, "complete": True, "facts": [["Server", "Up" if up else "Down"]]}}, None


def setup(settings: dict) -> str:
    """What to paste into a terminal on the Ansible server. Starts with a space, which
    keeps it (and the key) out of the shell's history on most systems. Several Homebases can
    share the server, so scripts from a newer one are left alone; only the settings are this one's."""
    plugin = Path(__file__).with_name("ansible_callback.py").read_text()
    checker = Path(__file__).with_name("ansible_jobs.py").read_text()
    return f""" (
umask 077
mkdir -p ~/.config/homebase/ansible.d ~/.ansible/plugins/callback
settings=~/.config/homebase/ansible.d/$(printf '%s' '{settings["url"]}' | sed 's#^[a-z]*://##; s#[^A-Za-z0-9.-]#-#g').json
rm -f "$settings"
cat > "$settings" <<'END_OF_HOMEBASE'
{json.dumps(settings, indent=1)}
END_OF_HOMEBASE
installed=$(sed -n 's/^VERSION = \\([0-9][0-9]*\\)$/\\1/p' ~/.ansible/plugins/callback/homebase.py 2>/dev/null)
if [ "${{installed:-0}}" -gt {VERSION} ]; then
echo "Kept the scripts already here: they are from a newer Homebase."
else
cat > ~/.ansible/plugins/callback/homebase.py <<'END_OF_HOMEBASE'
{plugin}END_OF_HOMEBASE
cat > ~/.config/homebase/homebase-jobs.py <<'END_OF_HOMEBASE'
{checker}END_OF_HOMEBASE
fi
python3 ~/.ansible/plugins/callback/homebase.py "$settings"
)
"""


def setup_jobs() -> str:
    """Pasted after setup(), if wanted: everything the jobs checker needs, for a project it finds in the folder
    this is pasted in. Allows only previews, and never changes a jobs.json that is there. Without admin rights, so cron."""
    folder = Path(__file__).with_name("playbooks")
    playbooks = "".join(f"cat > ~/.config/homebase/playbooks/{name} <<'END_OF_HOMEBASE'\n{(folder / name).read_text()}END_OF_HOMEBASE\n"
                        for name in PLAYBOOKS)
    return f""" (
umask 077
project=$PWD here=~/.config/homebase
installed=$(sed -n 's/^VERSION = \\([0-9][0-9]*\\)$/\\1/p' ~/.ansible/plugins/callback/homebase.py 2>/dev/null)
if [ "${{installed:-0}}" -le {VERSION} ]; then
mkdir -p ~/.config/homebase/playbooks
{playbooks}fi
command -v ansible-playbook >/dev/null || {{ echo "Jobs not set up: ansible-playbook isn't on this user's PATH."; exit 1; }}
new=
if [ -e "$here/jobs.json" ]; then
echo "Kept your jobs.json."
else
case "$project$here" in *[!A-Za-z0-9_./-]*) echo "Jobs not set up: this folder's name has a space or an unusual character."; exit 1;; esac
ansible all --list-hosts 2>/dev/null | grep -q '^  *hosts ([1-9]' || {{ echo "Jobs not set up: no servers found from this folder. Go to the folder with your ansible.cfg and inventory (cd ...), and paste this again."; exit 1; }}
cat > "$here/jobs.json" <<END_OF_HOMEBASE
{{"project": "$project",
 "jobs": [
  {{"name": "maintain", "label": "Maintain a server", "playbook": "$here/playbooks/maintain.yml",
   "inputs": [{{"name": "target", "label": "Server", "values": {{"group": "all"}}}}]}},
  {{"name": "check-updates", "label": "Check for updates", "playbook": "$here/playbooks/check-updates.yml", "inputs": []}}
 ]}}
END_OF_HOMEBASE
new=yes
fi
add= readable=yes
# Never write over a crontab that's there but can't be read just now.
old=$(LC_ALL=C crontab -l 2>&1) || case "$old" in *"no crontab for"*) old=;; *) readable=;; esac
path="PATH=$(dirname "$(command -v ansible-playbook)"):/usr/local/bin:/usr/bin:/bin"
case "$old" in *homebase-jobs.py*) ;; *)
systemctl cat homebase-jobs.timer >/dev/null 2>&1 || add="*/2 * * * * $path python3 $here/homebase-jobs.py 2>&1 | logger -t homebase-jobs";; esac
[ -z "$new" ] || case "$old" in *playbooks/check-updates.yml*) ;; *)
add="${{add:+$add
}}15 6 * * * cd $project && $path ansible-playbook $here/playbooks/check-updates.yml 2>&1 | logger -t homebase-updates";; esac
if [ -n "$add" ]; then
[ -n "$readable" ] && printf '%s\\n' ${{old:+"$old"}} "$add" | crontab - && echo "Added to this user's crontab (crontab -e to change):$(printf '\\n%s' "$add")" || echo "No crontab here: run python3 $here/homebase-jobs.py every 2 minutes yourself."
fi
[ -z "$new" ] || {{ echo "Looking for updates on your servers, so Homebase can show them..."; ansible-playbook "$here/playbooks/check-updates.yml"; }}
python3 "$here/homebase-jobs.py" && echo "Jobs are set up. Allowed: $here/jobs.json"
[ -z "$new" ] || echo "Homebase can only preview them. To let it maintain a server for real after you approve, add \\"run\\": {{}} to that job there."
)
"""
