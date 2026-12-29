"""The tools Homebase can watch: one module each, added from the Systems page.

They run in the checks container (homebase/system/checks.py), never in the web
app, which only reads the descriptions. A module has:

- NAME: the tool's name, shown for an integration that has none of its own.
- SOURCES: the kinds of report it makes. The first one is in every run, so it is
  the one whose silence raises a card.
- ABOUT: optional, what the connection is, shown above WILL.
- WILL, WONT: what the connection can and can't do, shown before saving.
- ADDRESS: what its address is: "host", "port" (a host that may end in ":port"), "url", or "none": its name stands in.
- SECRET, SECRET_HELP: what its key is called, and how to make one. Empty without a key.
- RUNS: the kind of report made from the playbook results it sends itself, or None.
  With it, setup(settings) is the script that makes it send them, and
  setup_jobs(validate_jobs(answers)) what makes it take jobs; look(settings) finds what the answers could be.
- REPORTS: the kind of report made from the plain "it worked" or "it failed" it sends itself, or None. Also with setup().
  Nothing looks at such a tool, so run() is never called and `every` is how often it should report.
- run(address, secret, folder): one round of checks. Returns ({kind: {"findings",
  "complete", "facts"}}, remember); a kind may add "devices", the network's devices
  to list on its page: {"mac", "name", "ip", "vendor", "dhcp", "reserved"} each. remember() is called once the reports are
  handed over. `folder` is the integration's own, for what must outlast a run.
"""

from homebase.tools import ansible, pihole, script, server, web

TOOLS = {"pihole": pihole, "ansible": ansible, "server": server, "web": web, "script": script}
