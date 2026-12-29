"""Sends the result of each playbook to Homebase. Put there by Homebase's Systems page.

Belongs in ~/.ansible/plugins/callback/homebase.py. Each Homebase it reports to has
its own settings file in ~/.config/homebase/ansible.d/: delete one to stop reporting to
that Homebase, or this file to stop them all. Run it by itself to test the connection
(give a settings file to test only that one).

It sends the playbook's name, each host's result and the name of the task that
failed, and each host's ansible_host and proxmox_vmid if it has them. If a playbook runs
"apt list --upgradable", also the names of those packages,
and whether /run/reboot-required exists if it looks at that. If a playbook sets the fact
homebase_proxmox, that report. When Homebase asked for the run (ansible_jobs.py sets
HOMEBASE_REQUEST), that Homebase alone also gets the messages of its debug tasks, and the
name of each task called "step: ..." as it starts. Never other output,
variables or passwords. It can't stop or slow a playbook
beyond a few seconds: any problem is only a warning. For a run Homebase asked for it waits
up to five minutes at the end, as that run may have restarted Homebase itself.
"""

import glob
import json
import os
import sys
import re
import ssl
import time
import urllib.error
import urllib.request

try:
    from ansible import context
    from ansible.plugins.callback import CallbackBase
except ImportError:   # run by itself
    context, CallbackBase = None, object

DOCUMENTATION = """
name: homebase
type: notification
short_description: Sends playbook results to Homebase
description: Sends each playbook's result per host to Homebase.
"""

# Of this file and ansible_jobs.py together. Raise it when either changes what it does: Homebase then
# asks for the setup script to be run again, and the script never puts an older version over a newer one.
VERSION = 3
SETTINGS = "~/.config/homebase/ansible.d"
OLD_SETTINGS = "~/.config/homebase/ansible.json"   # from before one file per Homebase; still read
TIMEOUT = 5
MESSAGES_MAX = 20
STEP = "step: "
WAITS = (5, 10, 15, 30, 60, 60, 60, 60)   # seconds between tries, while Homebase may be restarting
DEBUG = ("debug", "ansible.builtin.debug", "ansible.legacy.debug")
# openssl/noble-updates,noble-security 3.0.13 amd64 [upgradable from: 3.0.12]
PACKAGE = re.compile(r"^([^/\s]+)/(\S+) \S+ \S+ \[upgradable from: ")


def homebases():
    """Each Homebase's settings, once per address; its own file wins over the old shared one."""
    found = {}
    for path in [os.path.expanduser(OLD_SETTINGS)] + sorted(glob.glob(os.path.join(os.path.expanduser(SETTINGS), "*.json"))):
        try:
            with open(path) as file:
                settings = json.load(file)
        except FileNotFoundError:
            continue
        found[settings["url"]] = settings
    return list(found.values())


def asked_by():
    """(url, request id) of the Homebase that asked for this run, from HOMEBASE_REQUEST="<url> <id>"."""
    url, _, request = os.environ.get("HOMEBASE_REQUEST", "").partition(" ")
    return (url, int(request)) if request.isdigit() else None


def send(data, messages=()):
    """To every Homebase. One that fails doesn't stop the others; its problem is raised after."""
    every, problems, answer, asker = homebases(), [], None, asked_by()
    if not every:
        raise OSError("no settings in " + SETTINGS)
    for settings in every:
        try:
            if asker and asker[0] == settings["url"]:
                answer = post_patiently(settings, dict(data, request=asker[1], messages=list(messages)))
            else:
                answer = post(settings, data)
        except (OSError, ValueError) as error:
            problems.append("%s: %s" % (settings["url"], error))
    if problems:
        raise OSError("; ".join(problems))
    return answer


def post(settings, data, path="/api/integrations/runs"):
    tls = None
    if settings["url"].startswith("https:"):
        tls = ssl.create_default_context()
        if settings["ca"]:
            tls.load_verify_locations(cadata="\n".join(settings["ca"]))
    request = urllib.request.Request(settings["url"] + path, json.dumps(data).encode(), {
        "Authorization": "Bearer " + settings["key"], "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT, context=tls) as response:
        return json.load(response)


def post_patiently(settings, data, path="/api/integrations/runs"):
    """post(), again and again while Homebase can't be reached. An answer that refuses is final."""
    for wait in WAITS:
        try:
            return post(settings, data, path)
        except urllib.error.HTTPError as error:
            if error.code < 500:
                raise
        except OSError:
            pass
        time.sleep(wait)
    return post(settings, data, path)


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "notification"
    CALLBACK_NAME = "homebase"
    CALLBACK_NEEDS_ENABLED = False   # being in the folder is enough

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.before = {}   # Ansible keeps counting when one command runs several playbooks

    def v2_playbook_on_start(self, playbook):
        path = os.path.abspath(playbook._file_name)
        # The folder too: many projects have a site.yml.
        self.name = os.path.join(os.path.basename(os.path.dirname(path)), os.path.basename(path))
        self.started, self.tasks, self.updates, self.addresses, self.play = time.time(), {}, {}, {}, None
        self.vmids, self.proxmox, self.messages = {}, None, []

    def v2_playbook_on_play_start(self, play):
        self.play = play

    def v2_playbook_on_task_start(self, task, is_conditional):
        asker, name = asked_by(), task.get_name()
        if not asker or not name.startswith(STEP):
            return
        for settings in homebases():
            if settings["url"] == asker[0]:
                try:
                    post(settings, {"step": name[len(STEP):]}, "/api/integrations/requests/%s/progress" % asker[1])
                except (OSError, ValueError):
                    pass   # only progress: the result comes at the end

    def _remember_address(self, result):
        """Its ansible_host and proxmox_vmid, so Homebase can match the server by those too."""
        host = getattr(result, "host", None) or result._host
        if host.get_name() in self.addresses or self.play is None:
            return
        try:
            found = self.play.get_variable_manager().get_vars(play=self.play, host=host, include_hostvars=False)
        except Exception:   # an address is a nice-to-have
            found = {}
        address, vmid = found.get("ansible_host"), found.get("proxmox_vmid")
        self.addresses[host.get_name()] = address if isinstance(address, str) and "{{" not in address else ""
        if str(vmid).isdigit():
            self.vmids[host.get_name()] = int(vmid)

    def _remember_task(self, result):
        self._remember_address(result)
        host = getattr(result, "host", None) or result._host
        task = getattr(result, "task", None) or result._task
        self.tasks[host.get_name()] = task.get_name()

    def v2_runner_on_failed(self, result, ignore_errors=False):
        if not ignore_errors:
            self._remember_task(result)

    def v2_runner_on_unreachable(self, result):
        self._remember_task(result)

    def v2_runner_on_ok(self, result):
        self._remember_address(result)
        data = result.result if hasattr(result, "result") else result._result
        report = (data.get("ansible_facts") or {}).get("homebase_proxmox")
        if isinstance(report, dict):
            self.proxmox = report
        task = getattr(result, "task", None) or result._task
        # Only for a run Homebase asked for: it's how a preview says what it would do. no_log hides msg.
        if asked_by() and task.action in DEBUG and "msg" in data and len(self.messages) < MESSAGES_MAX:
            message = data["msg"]
            self.messages.append({"task": task.get_name() or task.action,
                                  "message": message if isinstance(message, str) else json.dumps(message, indent=1)})
        try:
            self._look_for_updates(result)
        except Exception as error:
            self._display.warning("Homebase couldn't read the updates: %s" % error)

    def _look_for_updates(self, result):
        data = result.result if hasattr(result, "result") else result._result
        host = (getattr(result, "host", None) or result._host).get_name()
        args = (getattr(result, "task", None) or result._task).args
        command = data.get("cmd") or ""
        command = command if isinstance(command, str) else " ".join(command)
        found = {}
        # grep answers 1 when nothing is upgradable; any other code says nothing.
        if re.search(r"\bapt(-get)? list .*--upgrad[e]?able", command) and (
                data.get("rc") == 0 or data.get("rc") == 1 and "grep" in command):
            packages = [match for match in map(PACKAGE.match, data.get("stdout_lines") or ()) if match]
            found["security"] = [match[1] for match in packages if "-security" in match[2]]
            found["other"] = [match[1] for match in packages if "-security" not in match[2]]
        elif "stat" in data and str(args.get("path", "")).endswith("run/reboot-required"):
            found["reboot"] = bool(data["stat"].get("exists"))
        elif re.search(r"(test|\[) -[ef] \S*run/reboot-required\s*\]?\s*$", command):
            found["reboot"] = data.get("rc") == 0
        if found:
            self.updates.setdefault(host, {}).update(found)

    def v2_playbook_on_stats(self, stats):
        try:
            self._report(stats)
        except Exception as error:   # whatever it is, the playbook matters more
            self._display.warning("Homebase didn't get this playbook's result: %s" % error)

    def _report(self, stats):
        hosts = {}
        for host in stats.processed:
            now = stats.summarize(host)
            was = self.before.get(host, {})
            self.before[host] = now
            count = {key: value - was.get(key, 0) for key, value in now.items()}
            if not any(count.values()):
                continue   # only in an earlier playbook of this command
            result = "unreachable" if count["unreachable"] else "failed" if count["failures"] else "ok"
            hosts[host] = {"result": result, "changed": count["changed"],
                           "task": "" if result == "ok" else self.tasks.get(host, "")}
            if self.addresses.get(host):
                hosts[host]["address"] = self.addresses[host]
            if host in self.vmids:
                hosts[host]["vmid"] = self.vmids[host]
            if "security" in self.updates.get(host, {}):
                hosts[host]["updates"] = {"reboot": False, **self.updates[host]}
        if not hosts:
            return
        options, name = context.CLIARGS, self.name
        # Part of a playbook says nothing about the rest of it, so it's listed by itself.
        for flag, value in (("--tags", options.get("tags")), ("--skip-tags", options.get("skip_tags")),
                            ("--start-at-task", options.get("start_at_task"))):
            value = value if isinstance(value, str) else ",".join(value or ())
            if value and value != "all":
                name += " %s %s" % (flag, value)
        run = {"playbook": name, "check": bool(options.get("check")), "limited": bool(options.get("subset")),
               "seconds": int(time.time() - self.started), "hosts": hosts}
        if self.proxmox is not None:
            run["proxmox"] = self.proxmox
        send(run, self.messages)


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1:
            with open(sys.argv[1]) as file:
                every = [json.load(file)]
        else:
            every = homebases()
        for settings in every:
            print("Connected to Homebase as %s. The next playbook will show up there." % post(settings, {})["name"])
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit("Could not reach Homebase: %s" % error)
