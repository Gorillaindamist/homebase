"""A script or scheduled job of your own: did it work, and does it still run?

Homebase can't look at one. It tells Homebase itself, with a key that can do nothing else:
setup(settings) makes a small command to put in front of it, which passes on its exit code.
Anything else that can send a web request may do the same (POST /api/integrations/report).
"""

from pathlib import Path

NAME = "Script or scheduled job"
SOURCES = ()
RUNS = None
REPORTS = "script"
ADDRESS = "none"
WILL = ("Receive whether it worked each time it runs, and its exit code",
        "Alert when it fails, or when it hasn't run for too long")
WONT = ("Start, stop or change it",
        "Receive what it prints")
SECRET = SECRET_HELP = ""


def run(address: str, secret: str, folder: Path) -> tuple:
    raise NotImplementedError("it reports by itself; the checks container never gets it")


def setup(settings: dict) -> str:
    """What to paste into a terminal where the script runs, as the user that runs it. Starts with a space,
    which keeps it (and the key) out of the shell's history on most systems."""
    name = settings["name"]
    trust = f"""cat > {name}.pem <<'END_OF_HOMEBASE'
{chr(10).join(settings["ca"])}
END_OF_HOMEBASE
echo "cacert = \\"$PWD/{name}.pem\\"" >> {name}.curl
""" if settings["ca"] else ""
    # Two files: the key stays out of the process list, where a command's arguments are for all to see.
    return f""" (
umask 077
mkdir -p ~/.config/homebase/scripts && cd ~/.config/homebase/scripts || exit 1
cat > {name}.curl <<'END_OF_HOMEBASE'
url = "{settings["url"]}/api/integrations/report"
header = "Authorization: Bearer {settings["key"]}"
header = "Content-Type: application/json"
END_OF_HOMEBASE
{trust}cat > {name} <<'END_OF_HOMEBASE'
#!/bin/sh
# Runs a command, tells Homebase whether it worked, and ends with the same exit code.
# Without a command: only says that it worked.
code=0
if [ $# -gt 0 ]; then "$@"; code=$?; fi
printf '{{"exit_code": %d}}' "$code" | curl -fsS -m 10 --retry 5 --retry-connrefused -K "$0.curl" -d @- -o /dev/null || echo "Homebase couldn't be told" >&2
exit "$code"
END_OF_HOMEBASE
chmod 700 {name}
curl -fsS -m 10 -K {name}.curl -d '{{}}' -o /dev/null && echo "Connected to Homebase. Put this in front of your command: $PWD/{name}"
)
"""
