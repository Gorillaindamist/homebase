"""The tools Homebase can watch: one module each, added from the Systems page.

They run in the checks container (homebase/system/checks.py), never in the web
app, which only reads the descriptions. A module has:

- NAME: the tool's name, also its `system` in reports.
- SOURCES: the kinds of report it makes. The first one is in every run, so it is
  the one whose silence raises a card.
- WILL, WONT: what the connection can and can't do, shown before saving.
- SECRET, SECRET_HELP: what its key is called, and how to make one.
- run(address, secret, folder): one round of checks. Returns ({kind: {"findings",
  "complete", "facts"}}, remember); remember() is called once the reports are
  handed over. `folder` is the integration's own, for what must outlast a run.
"""

from homebase.tools import pihole

TOOLS = {"pihole": pihole}
