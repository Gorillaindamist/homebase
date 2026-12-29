"""Runs the jobs Homebase asks for, if this Ansible server allows them. Put there by Homebase's Systems page.

Belongs in ~/.config/homebase/homebase-jobs.py, run every few minutes by a timer as the
user that runs Ansible. Homebase never connects to this server: this asks it.

Only the jobs in ~/.config/homebase/jobs.json can run, and only with the values listed
there. Homebase never writes that file: you do. Each visit sends it to every Homebase
(so it can offer those jobs), with the names and addresses (ansible_host) in the inventory,
and takes at most one request, which it checks against the file again. After a job it asks again right away. Every job runs as a preview, with --check, unless its entry has "run" and someone in
Homebase approved that preview: then the same job runs for real, with the extra variables "run"
lists ({} for none). Leave "run" out and the job can never do more than preview:

    {"project": "/home/ansible/my-project", "inventory": "inventory/hosts.ini",
     "jobs": [{"name": "snapshot", "label": "Snapshot",
               "playbook": "playbooks/proxmox/proxmox-snapshots.yml", "run": {"create": true},
               "inputs": [{"name": "vmid", "label": "Guest", "values": ["100", "102"]}]},
              {"name": "patch-preview", "label": "Patching preview", "playbook": "playbooks/update-servers.yml",
               "inputs": [{"name": "limit", "label": "Servers", "values": ["web", "all"], "limit": true}]}]}

"inventory" (-i, inside the project) is optional: without it, the project's ansible.cfg decides. Values can
come from the inventory instead of a list: {"group": "web"} for the names of its hosts, or
{"group": "web", "var": "proxmox_vmid"} for that variable of each. A job without any value isn't offered. An input is an extra variable (-e), or with "limit": true the hosts it runs on. The
homebase plugin sends the result, with the preview's debug messages, to the Homebase
that asked. Run it with --dry-run to see what it would send, without asking for anything.
"""

import fcntl
import importlib.util
import json
import os
import subprocess
import sys
import time
import urllib.error

JOBS = os.path.expanduser("~/.config/homebase/jobs.json")
PLUGIN = os.path.expanduser("~/.ansible/plugins/callback/homebase.py")
LOCK = os.path.expanduser("~/.config/homebase/jobs.lock")
TIMEOUT = 30 * 60   # a job that runs longer than this is stopped
MORE_WITHIN = 4 * 60   # take another job only this soon after starting: a service with a time limit must fit a whole one after it


def plugin():
    spec = importlib.util.spec_from_file_location("homebase_plugin", PLUGIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def inventory(settings):
    args = ["ansible-inventory", "--list"]
    if settings.get("inventory"):
        args += ["-i", os.path.join(settings["project"], settings["inventory"])]
    return json.loads(subprocess.run(args, cwd=settings["project"], stdout=subprocess.PIPE, check=True, timeout=60).stdout)


def addresses(found):
    """{host: its ansible_host}, so Homebase can keep an eye on a server that gets another address."""
    every = {host: known.get("ansible_host") for host, known in found["_meta"]["hostvars"].items()}
    return {host: value for host, value in every.items() if isinstance(value, str) and "{{" not in value}


def from_inventory(settings, found):
    """Replace each {"group", "var"} by the values the inventory has for it now."""
    wanted = [i for job in settings["jobs"] for i in job["inputs"] if isinstance(i["values"], dict)]

    def hosts(group):
        entry = found.get(group, {})
        return entry.get("hosts", []) + [host for child in entry.get("children", []) for host in hosts(child)]
    for item in wanted:
        names, var = list(dict.fromkeys(hosts(item["values"]["group"]))), item["values"].get("var")
        known = found["_meta"]["hostvars"]
        item["values"] = [known[n][var] for n in names if var in known.get(n, {})] if var else names


def allowed():
    with open(JOBS) as file:
        settings = json.load(file)
    try:
        found = inventory(settings)
    except (OSError, ValueError, subprocess.SubprocessError):
        if any(isinstance(i["values"], dict) for job in settings["jobs"] for i in job["inputs"]):
            raise
        found = {"_meta": {"hostvars": {}}}   # plain lists work without it
    from_inventory(settings, found)
    settings["jobs"] = [job for job in settings["jobs"] if all(i["values"] for i in job["inputs"])]
    jobs = {job["name"]: job for job in settings["jobs"]}
    for job in jobs.values():
        job["inventory"] = settings.get("inventory", "")
    return settings["project"], jobs, addresses(found)


def catalog(jobs):
    """What Homebase may offer: no playbook paths, only names, labels and values."""
    return [{"name": job["name"], "label": job["label"], "runs": isinstance(job.get("run"), dict),
             "inputs": [{"name": i["name"], "label": i["label"], "values": [str(v) for v in i["values"]]} for i in job["inputs"]]}
            for job in jobs.values()]


def command(project, job, inputs, run=False):
    """The ansible-playbook command for a request, or ValueError if this server doesn't allow it."""
    if not isinstance(inputs, dict) or set(inputs) != {i["name"] for i in job["inputs"]}:
        raise ValueError("inputs don't match %s" % job["name"])
    if run and not isinstance(job.get("run"), dict):
        raise ValueError("%s may only be previewed" % job["name"])
    args, extra = ["ansible-playbook"] + ([] if run else ["--check"]) + [os.path.join(project, job["playbook"])], {}
    if job["inventory"]:
        args += ["-i", os.path.join(project, job["inventory"])]
    for item in job["inputs"]:
        value = inputs[item["name"]]
        if value not in [str(v) for v in item["values"]]:
            raise ValueError("%s isn't allowed for %s" % (value, item["name"]))
        if item.get("limit"):
            args.append("--limit=" + value)
        else:
            extra[item["name"]] = value
    if run:
        extra.update(job["run"])
    if extra:
        args += ["--extra-vars", json.dumps(extra)]   # JSON: a value can't add a variable of its own
    return args


def visit(hb, settings, project, jobs, hosts):
    """Whether there was a request, so there may be another."""
    try:
        taken = hb.post(settings, {"jobs": catalog(jobs), "hosts": hosts, "version": hb.VERSION}, "/api/integrations/requests/take")["request"]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False   # a Homebase from before jobs: nothing to ask it
        raise
    if not taken:
        return False
    code = -1
    try:
        job = jobs.get(taken["job"])
        if job is None:
            raise ValueError("%s isn't in %s" % (taken["job"], JOBS))
        args = command(project, job, taken["inputs"], taken.get("run") is True)
        print("Request %s: %s" % (taken["id"], " ".join(args)), flush=True)
        env = dict(os.environ, HOMEBASE_REQUEST="%s %s" % (settings["url"], taken["id"]))
        code = subprocess.run(args, cwd=project, env=env, timeout=TIMEOUT).returncode
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        print("Request %s not run: %s" % (taken["id"], error), file=sys.stderr)
    hb.post_patiently(settings, {"exit_code": code}, "/api/integrations/requests/%s/finish" % taken["id"])
    return True


def main():
    project, jobs, hosts = allowed()
    if "--dry-run" in sys.argv:
        print(json.dumps({"jobs": catalog(jobs), "hosts": hosts}, indent=1))
        return
    with open(LOCK, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return   # the last visit is still running a job
        hb, problems, started = plugin(), [], time.monotonic()
        asking = hb.homebases()
        while asking:
            for settings in list(asking):
                try:
                    more = visit(hb, settings, project, jobs, hosts)
                except (OSError, ValueError, KeyError) as error:
                    problems.append("%s: %s" % (settings["url"], error))
                    more = False
                if not more:
                    asking.remove(settings)
                elif time.monotonic() - started > MORE_WITHIN:
                    asking = []
                    break
                else:
                    project, jobs, hosts = allowed()   # either file may have changed during the job
        if problems:
            raise SystemExit("; ".join(problems))


if __name__ == "__main__":
    main()
