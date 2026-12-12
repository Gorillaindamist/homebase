"""An Ansible server: is it up, and how did its playbooks go?

Homebase never signs in to it. Whether it's up is seen from outside; the results
are sent by the server itself, by ansible_callback.py in Ansible's plugin folder,
with a key that can do nothing else (see features/playbooks.py).
"""

import json
import socket
from pathlib import Path

NAME = "Ansible"
SOURCES = ("ansible",)
RUNS = "ansible-runs"
WILL = ("Check that the server answers on your network (port 22, without signing in)",
        "Receive the result of each playbook it runs: the playbook's name, its hosts, and the task that failed")
WONT = ("Sign in to the server or to the machines it manages",
        "Start or change playbooks",
        "Receive task output, variables or passwords")
SECRET = SECRET_HELP = ""
PORT = 22
TIMEOUT = 3
TRIES = 3


def up(host: str, port: int = PORT) -> bool:
    for _ in range(TRIES):
        try:
            socket.create_connection((host, port), TIMEOUT).close()
            return True
        except ConnectionRefusedError:
            return True   # nothing listens there, but the machine answered
        except OSError:
            pass
    return False


def run(address: str, secret: str, folder: Path) -> tuple:
    """One round of checks; see homebase/tools/__init__.py."""
    answers = up(address)
    findings = [] if answers else [{
        "fingerprint": "up", "severity": "critical", "title": f"[{address}] The Ansible server can't be reached",
        "description": f"No answer on port {PORT} after {TRIES} tries. Scheduled playbooks may not be running.\n\n"
                       "Check that the machine is on and connected. If a firewall on it drops that port for "
                       "Homebase's server, allow it."}]
    return {"ansible": {"findings": findings, "complete": True, "facts": [["Server", "Up" if answers else "Down"]]}}, None


def setup(settings: dict) -> str:
    """What to paste into a terminal on the Ansible server. Starts with a space, which
    keeps it (and the key) out of the shell's history on most systems."""
    plugin = Path(__file__).with_name("ansible_callback.py").read_text()
    return f""" (
umask 077
mkdir -p ~/.config/homebase ~/.ansible/plugins/callback
rm -f ~/.config/homebase/ansible.json
cat > ~/.config/homebase/ansible.json <<'END_OF_HOMEBASE'
{json.dumps(settings, indent=1)}
END_OF_HOMEBASE
cat > ~/.ansible/plugins/callback/homebase.py <<'END_OF_HOMEBASE'
{plugin}END_OF_HOMEBASE
python3 ~/.ansible/plugins/callback/homebase.py
)
"""
