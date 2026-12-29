"""An Ansible server: is it up, and how did its playbooks go?

Homebase never signs in to it. Whether it's up is seen from outside; the results
are sent by the server itself, by ansible_callback.py in Ansible's plugin folder,
with a key that can do nothing else (see features/playbooks.py).
"""

import json
import re
from pathlib import Path

from homebase.common.errors import ValidationError
from homebase.tools import server
from homebase.tools.ansible_callback import VERSION

NAME = "Ansible"
SOURCES = ("ansible",)
RUNS = "ansible-runs"
REPORTS = None
ADDRESS = "host"
ABOUT = ("Homebase is the orchestrator: it doesn't do the work. It asks your Ansible server for a job, "
         "Ansible does it with your playbooks, and Homebase shows you the result. You need Ansible already set up and able to reach your servers.")
WILL = ("Check that the server answers on your network, without signing in",
        "Receive the result of each playbook it runs: the playbook's name, its hosts with their addresses, and the task that failed",
        "Receive which updates a server waits for, from playbooks that run “apt list --upgradable”",
        "Receive the names and addresses in its inventory, if you let it take jobs, so you can watch those servers too",
        "Receive a Proxmox report (guests, snapshots, storage, backups) from a playbook that makes one")
WONT = ("Sign in to the server or to the machines it manages",
        "Run anything itself: your Ansible server collects what you ask for, and only runs jobs you allowed there",
        "Change your playbooks or inventory",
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


def look(settings: dict) -> str:
    """What to paste to have the server say which projects, groups and playbooks it has. Leaves nothing behind."""
    return f""" HOMEBASE_LOOK='{json.dumps(settings)}' python3 - <<'END_OF_HOMEBASE'
{Path(__file__).with_name("ansible_look.py").read_text()}END_OF_HOMEBASE
"""


def validate_found(sent) -> list[dict]:
    """The projects ansible_look.py found. What couldn't be an answer to setup_jobs() is refused."""
    def items(value, most: int) -> list:
        if not isinstance(value, list) or len(value) > most or not all(isinstance(item, dict) for item in value):
            raise ValidationError("This isn't a list of Ansible projects.")
        return value

    def answer(field: str, value) -> str:
        if not isinstance(value, str) or len(value) > 200 or not _ANSWERS[field][0].fullmatch(value):
            raise ValidationError(f"{field}: {_ANSWERS[field][2]}")
        return value

    def groups(value) -> dict:
        if not isinstance(value, dict) or len(value) > 100 or not all(type(count) is int and 0 < count < 100_000 for count in value.values()):
            raise ValidationError("groups must be names with how many servers they have.")
        return {answer("group", name): count for name, count in value.items()}
    return [{"path": answer("project", project.get("path")),
             "inventories": [{"path": answer("inventory", entry.get("path")), "groups": groups(entry.get("groups"))}
                             for entry in items(project.get("inventories"), 6)],
             "playbooks": [{"path": answer("playbook", entry.get("path")),
                            "variable": answer("variable", entry["variable"]) if entry.get("variable") else ""}
                           for entry in items(project.get("playbooks"), 100)]}
            for project in items(sent, 5)]


def validate_jobs(sent) -> dict:
    """The answers setup_jobs() needs. They end up in a command someone pastes in a terminal, so only
    plain names and paths pass. Whether they're right, only the script can tell: it looks on the server."""
    if not isinstance(sent, dict):
        raise ValidationError("jobs must be an object.")
    clean = {}
    for field, (pattern, default, what) in _ANSWERS.items():
        value = sent.get(field) or default
        if not isinstance(value, str) or len(value) > 200 or not pattern.fullmatch(value.strip()):
            raise ValidationError(what)
        clean[field] = value.strip()
    if not isinstance(sent.get("run", False), bool):
        raise ValidationError("run must be true or false.")
    return {**clean, "run": sent.get("run", False)}


_PATH = r"[A-Za-z0-9_.][A-Za-z0-9_./-]*"
_ANSWERS = {   # pattern, default, what to say when it's wrong
    "project": (re.compile(r"(/|~/)[A-Za-z0-9_./-]*"), "", "The project folder must be a full path, such as /home/ansible/my-project, without spaces."),
    "inventory": (re.compile(rf"(/?{_PATH})?"), "", "The inventory must be a path inside the project, such as inventory/hosts.ini, without spaces."),
    "group": (re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*"), "all", "The group must be one name from your inventory, such as web."),
    "playbook": (re.compile(rf"(/?{_PATH}\.ya?ml)?"), "", "The playbook must be a path inside the project that ends in .yml or .yaml, without spaces."),
    "variable": (re.compile(r"[a-z][a-z0-9_]{0,49}"), "target", "The variable must be lower-case letters, digits or _."),
}

# Reads the inventory; ends with an error unless the group in its argument has servers.
_CHECK_GROUP = """
import json, sys
try:
    found = json.load(sys.stdin)
except ValueError:
    sys.exit("Ansible could not read the inventory.")
def hosts(group):
    entry = found.get(group, {})
    return set(entry.get("hosts", [])).union(*map(hosts, entry.get("children", [])))
servers = sorted(hosts(sys.argv[1]))
if not servers:
    sys.exit("No servers in the group %s. Groups with servers: %s." % (sys.argv[1], ", ".join(g for g in found if g != "_meta" and hosts(g)) or "none"))
print("Servers in %s: %s" % (sys.argv[1], ", ".join(servers)))
"""


def setup_jobs(answers: dict) -> str:
    """Pasted after setup(), if wanted: everything the jobs checker needs. The answers are validate_jobs()'s; the script
    checks them on the server first. Never changes a jobs.json that is there. Without admin rights, so cron."""
    folder = Path(__file__).with_name("playbooks")
    playbooks = "".join(f"cat > ~/.config/homebase/playbooks/{name} <<'END_OF_HOMEBASE'\n{(folder / name).read_text()}END_OF_HOMEBASE\n"
                        for name in PLAYBOOKS)
    group, inventory, own = answers["group"], answers["inventory"], answers["playbook"]
    maintain = {"name": "maintain", "label": "Maintain a server", "playbook": own or "$here/playbooks/maintain.yml",
                "inputs": [{"name": answers["variable"] if own else "target", "label": "Server", "values": {"group": group}}],
                **({"run": {}} if answers["run"] else {})}
    look = {"name": "check-updates", "label": "Check for updates", "playbook": "$here/playbooks/check-updates.yml",
            "inputs": [{"name": "servers", "label": "Servers", "values": [group]}]}
    head = json.dumps({"project": "$project", **({"inventory": inventory} if inventory else {})})[:-1]
    use = f" -i {inventory}" if inventory else ""
    after = ("Once you approve a preview, Homebase can maintain a server for real." if answers["run"] else
             'Homebase can only preview. To let it maintain a server for real after you approve, add \\"run\\": {} to that job there.')
    return f""" (
umask 077
here=~/.config/homebase
no() {{ echo "Jobs not set up, and nothing changed for them: $1 Press New key in Homebase to try again."; exit 1; }}
command -v ansible-playbook >/dev/null || no "ansible-playbook isn't on this user's PATH."
project=$(cd {answers["project"]} 2>/dev/null && pwd) || no "there is no folder {answers["project"]} here."
cd "$project" || exit 1
case "$project$here" in *[!A-Za-z0-9_./-]*) no "a folder's name has a space or an unusual character.";; esac
{f'[ -e {inventory} ] || no "there is no inventory {inventory} in $project."' if inventory else ":"}
{f'[ -f {own} ] || no "there is no playbook {own} in $project."' if own else ":"}
servers=$(ansible-inventory{use} --list 2>/dev/null | python3 -c '{_CHECK_GROUP}' {group} 2>&1) || no "$servers"
echo "$servers"
installed=$(sed -n 's/^VERSION = \\([0-9][0-9]*\\)$/\\1/p' ~/.ansible/plugins/callback/homebase.py 2>/dev/null)
if [ "${{installed:-0}}" -le {VERSION} ]; then
mkdir -p ~/.config/homebase/playbooks
{playbooks}fi
jobs=$(cat <<END_OF_HOMEBASE
{head},
 "jobs": [
  {json.dumps(maintain)},
  {json.dumps(look)}
 ]}}
END_OF_HOMEBASE
)
new=
if [ -e "$here/jobs.json" ]; then
printf '%s\\n' "Kept the jobs.json that is there. With your answers it would be:" "$jobs"
else
printf '%s\\n' "$jobs" > "$here/jobs.json"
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
}}15 6 * * * cd $project && $path ansible-playbook{use} -e servers={group} $here/playbooks/check-updates.yml 2>&1 | logger -t homebase-updates";; esac
if [ -n "$add" ]; then
[ -n "$readable" ] && printf '%s\\n' ${{old:+"$old"}} "$add" | crontab - && echo "Added to this user's crontab (crontab -e to change):$(printf '\\n%s' "$add")" || echo "No crontab here: run python3 $here/homebase-jobs.py every 2 minutes yourself."
fi
[ -z "$new" ] || {{ echo "Looking for updates on your servers, so Homebase can show them..."; ansible-playbook{use} -e servers={group} "$here/playbooks/check-updates.yml"; }}
python3 "$here/homebase-jobs.py" && echo "Jobs are set up. Allowed: $here/jobs.json"
[ -z "$new" ] || echo "{after}"
)
"""
