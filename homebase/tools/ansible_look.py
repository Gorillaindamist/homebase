"""Looks for Ansible projects on this server and tells Homebase their names, so you can pick from lists there.

Pasted by hand from Homebase's Systems page, which puts the address and a one-time key in HOMEBASE_LOOK. It
writes nothing, and sends only what it prints: the paths of projects, inventories and playbooks, the names of
groups with how many servers they have, and the variable a playbook takes its servers from.
"""

import json
import os
import re
import ssl
import subprocess
import urllib.error
import urllib.request

PLACES = ("~", "/etc/ansible", "/opt", "/srv")
DEPTH = 4
PROJECTS_MAX, INVENTORIES_MAX, GROUPS_MAX, PLAYBOOKS_MAX = 5, 5, 100, 100
SKIP = {"node_modules", "venv", "site-packages", "collections", "roles", "group_vars", "host_vars", "tasks", "vars",
        "vault", "templates", "files", "snap"}
# Anything else can't be used in the setup: as in homebase/tools/ansible.py, _ANSWERS.
PLAIN = re.compile(r"[A-Za-z0-9_./][A-Za-z0-9_./-]{0,199}")
GROUP = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,199}")
LIST = re.compile(r"^- ", re.M)   # a playbook is a list; an inventory in YAML has hosts: too
PLAY = re.compile(r"^(?:- |  )(?:hosts|(?:ansible\.builtin\.)?import_playbook):", re.M)
VARIABLE = re.compile(r"^(?:- |  )hosts:.*\{\{\s*([a-z][a-z0-9_]{0,49})\b", re.M)


def walk(top, depth):
    """(folder, its files) of each folder in it, not too deep, without hidden and well-known other ones."""
    for folder, folders, files in os.walk(top):
        level = 0 if folder == top else os.path.relpath(folder, top).count(os.sep) + 1
        folders[:] = sorted(f for f in folders if level < depth and not f.startswith(".") and f not in SKIP)
        yield folder, sorted(files)


def ours(path):
    """Ansible runs code from a project, so only one that nobody else could have changed."""
    found = os.stat(path)
    return found.st_uid in (os.getuid(), 0) and not found.st_mode & 0o002


def projects():
    """The folder this is pasted in, if it looks like one, then every folder with an ansible.cfg."""
    here, found = os.getcwd(), []
    if os.path.exists("ansible.cfg") or any(name.startswith(("inventory", "hosts")) for name in os.listdir(here)):
        found.append(here)
    for place in PLACES:
        for folder, files in walk(os.path.expanduser(place), DEPTH):
            if "ansible.cfg" in files:
                found.append(folder)
    usable = []
    for path in dict.fromkeys(map(os.path.realpath, found)):
        if not PLAIN.fullmatch(path):
            print("Left out, its name has a space or an unusual character: " + path)
        elif not all(ours(p) for p in (path, os.path.join(path, "ansible.cfg")) if os.path.exists(p)):
            print("Left out, other users can change it: " + path)
        else:
            usable.append(path)
    # A folder with another project in it, such as the home folder, is rarely the one meant: last.
    return sorted(usable, key=lambda path: any(other.startswith(path.rstrip("/") + "/") for other in usable))[:PROJECTS_MAX]


def groups(project, inventory):
    """{group: how many servers}, as Ansible itself sees them; empty if it can't."""
    args = ["ansible-inventory", "--list"] + (["-i", inventory] if inventory else [])
    try:   # its own session: it can't stop to ask for a vault password
        out = subprocess.run(args, cwd=project, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=30, start_new_session=True).stdout
        found = json.loads(out)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}

    def hosts(group):
        entry = found.get(group, {})
        return set(entry.get("hosts", [])).union(*map(hosts, entry.get("children", [])))
    counts = {name: len(hosts(name)) for name in found if name not in ("_meta", "ungrouped") and GROUP.fullmatch(name)}
    return dict([(name, count) for name, count in counts.items() if count][:GROUPS_MAX])


def inventories(project):
    """What ansible.cfg says (""), then files that look like one."""
    paths = [""]
    for folder, files in walk(project, 1):
        inside = os.path.basename(folder) in ("inventory", "inventories")
        for name in files:
            path = os.path.join(folder, name)
            if (name.startswith(("hosts", "inventory")) or inside) and not os.access(path, os.X_OK):   # one that runs is a program
                paths.append(os.path.relpath(path, project))
    found = [{"path": path, "groups": groups(project, path)} for path in paths[:INVENTORIES_MAX + 1] if not path or PLAIN.fullmatch(path)]
    return [entry for entry in found if entry["groups"]]


def playbooks(project):
    found = []
    for folder, files in walk(project, 3):
        for name in files:
            path = os.path.relpath(os.path.join(folder, name), project)
            if not name.endswith((".yml", ".yaml")) or not PLAIN.fullmatch(path):
                continue
            try:
                with open(os.path.join(folder, name), encoding="utf-8") as file:
                    text = file.read(200000)
            except (OSError, ValueError):
                continue
            if LIST.search(text) and PLAY.search(text):
                variable = VARIABLE.search(text)
                found.append({"path": path, "variable": variable[1] if variable else ""})
    return found[:PLAYBOOKS_MAX]


def send(settings, data):
    tls = None
    if settings["url"].startswith("https:"):
        tls = ssl.create_default_context()
        if settings["ca"]:
            tls.load_verify_locations(cadata="\n".join(settings["ca"]))
    request = urllib.request.Request(settings["url"] + "/api/integrations/found", json.dumps(data).encode(), {
        "Authorization": "Bearer " + settings["key"], "Content-Type": "application/json"})
    urllib.request.urlopen(request, timeout=10, context=tls).close()


def main():
    print("Looking for Ansible projects...", flush=True)
    found = [{"path": path, "inventories": inventories(path), "playbooks": playbooks(path)} for path in projects()]
    if not found:
        raise SystemExit("None found. Go to the folder with your ansible.cfg or inventory (cd ...), and paste this again.")
    for project in found:
        print(project["path"])
        for inventory in project["inventories"]:
            print("  %s: %s" % (inventory["path"] or "inventory from ansible.cfg", ", ".join("%s (%d)" % pair for pair in inventory["groups"].items())))
        print("  playbooks: " + (", ".join(p["path"] for p in project["playbooks"]) or "none"))
    try:
        send(json.loads(os.environ["HOMEBASE_LOOK"]), {"projects": found})
    except urllib.error.HTTPError as error:
        raise SystemExit("Homebase refused it (%s): the command works once, for 15 minutes. Make a new one there." % error.code)
    except OSError as error:
        raise SystemExit("Could not reach Homebase: %s" % error)
    print("Sent that list to Homebase. Go on there.")


if __name__ == "__main__":
    main()
