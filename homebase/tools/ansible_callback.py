"""Sends the result of each playbook to Homebase. Put there by Homebase's Systems page.

Belongs in ~/.ansible/plugins/callback/homebase.py, with its settings in
~/.config/homebase/ansible.json. Delete both files to stop it. Run it by itself to
test the connection.

It sends the playbook's name, each host's result and the name of the task that
failed. Never output, variables or passwords. It can't stop or slow a playbook
beyond a few seconds: any problem is only a warning.
"""

import json
import os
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

SETTINGS = "~/.config/homebase/ansible.json"
TIMEOUT = 5


def send(data):
    with open(os.path.expanduser(SETTINGS)) as file:
        settings = json.load(file)
    tls = None
    if settings["url"].startswith("https:"):
        tls = ssl.create_default_context()
        if settings["ca"]:
            tls.load_verify_locations(cadata="\n".join(settings["ca"]))
    request = urllib.request.Request(settings["url"] + "/api/integrations/runs", json.dumps(data).encode(), {
        "Authorization": "Bearer " + settings["key"], "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT, context=tls) as response:
        return json.load(response)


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
        self.started, self.tasks = time.time(), {}

    def _remember_task(self, result):
        host = getattr(result, "host", None) or result._host
        task = getattr(result, "task", None) or result._task
        self.tasks[host.get_name()] = task.get_name()

    def v2_runner_on_failed(self, result, ignore_errors=False):
        if not ignore_errors:
            self._remember_task(result)

    def v2_runner_on_unreachable(self, result):
        self._remember_task(result)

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
        if not hosts:
            return
        options, name = context.CLIARGS, self.name
        # Part of a playbook says nothing about the rest of it, so it's listed by itself.
        for flag, value in (("--tags", options.get("tags")), ("--skip-tags", options.get("skip_tags")),
                            ("--start-at-task", options.get("start_at_task"))):
            value = value if isinstance(value, str) else ",".join(value or ())
            if value and value != "all":
                name += " %s %s" % (flag, value)
        send({"playbook": name, "check": bool(options.get("check")), "limited": bool(options.get("subset")),
              "seconds": int(time.time() - self.started), "hosts": hosts})


if __name__ == "__main__":
    try:
        print("Connected to Homebase as %s. The next playbook will show up there." % send({})["name"])
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit("Could not reach Homebase: %s" % error)
