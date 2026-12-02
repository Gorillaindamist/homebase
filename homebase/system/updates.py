"""Asking the host to update Homebase, and reading how it went.

The app never updates itself. It creates an empty request file in a folder
shared with the host, where a systemd unit runs update.sh (see
docs/deployment.md). The host reports back in status/status.json, which the
container can only read.

A small ticket file next to the database remembers who asked, so the outcome
can be logged under their name after the app has been restarted.
"""

import contextlib
import fcntl
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app, g

from homebase import config
from homebase.features import activity

PICKUP_SECONDS = 120          # the host normally reacts within a second
STALLED_SECONDS = 30 * 60     # same as TimeoutStartSec in scripts/install-updater.sh
FINISHED = {"succeeded", "current", "failed", "rolled_back", "rollback_failed"}
FIELDS = ("state", "step", "started_at", "finished_at", "from", "to", "backup", "message")


class UpdateRefused(Exception):
    """An update can't be requested right now; the text says why."""


def _request_file() -> Path:
    return config.UPDATE_DIR / "request" / "requested"


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _host_status() -> dict:
    """The host's last report, or {} if the helper isn't set up."""
    data = _read_json(config.UPDATE_DIR / "status" / "status.json")
    return {key: data[key] for key in FIELDS if isinstance(data.get(key), str)}


def _age(stamp: str) -> float:
    try:
        then = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return float("inf")
    return time.time() - then.timestamp()


@contextlib.contextmanager
def _ticket():
    """The ticket as a dict, under a lock; changes are saved, even on a refusal."""
    path = Path(current_app.config["DATABASE_PATH"]).with_name("update-ticket.json")
    with open(path.with_name(path.name + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        ticket = _read_json(path)
        before = dict(ticket)
        try:
            yield ticket
        finally:
            if ticket != before:
                temporary = path.with_name(path.name + ".tmp")
                temporary.write_text(json.dumps(ticket))
                os.replace(temporary, path)


def _current(ticket: dict) -> dict:
    if not config.UI_UPDATES:
        return {"state": "off"}
    host = _host_status()
    if not host.get("state"):
        return {"state": "no_helper"}

    # Waiting for the host: until its report is about a newer run than the one
    # it showed when the button was pressed.
    asked = ticket.get("request")
    if asked and host.get("started_at", "") == asked["previous"]:
        waited = time.time() - asked["at"]
        return {"state": "requested" if waited < PICKUP_SECONDS else "not_responding"}

    if host["state"] == "running" and _age(host.get("started_at", "")) > STALLED_SECONDS:
        return {**host, "state": "failed",
                "message": "The update stopped without reporting a result. Check the update log on the server."}
    return host


def _log_outcome(ticket: dict) -> None:
    """Log a finished run once, under whoever asked for it."""
    host = _host_status()
    started = host.get("started_at", "")
    if host.get("state") not in FINISHED or not started or ticket.get("logged") == started:
        return
    asked = ticket.get("request")
    if asked and started == asked["previous"]:
        return
    ticket["logged"] = started
    ticket["request"] = None
    activity.record("update.finish", user=asked["user"] if asked else None, via="update-helper",
                    name=host["state"], message=host.get("message", ""),
                    from_commit=host.get("from", ""), to_commit=host.get("to", ""))


def current() -> dict:
    """Where the update stands. Also logs an outcome nobody has logged yet."""
    if not config.UI_UPDATES:
        return {"state": "off"}
    with _ticket() as ticket:
        _log_outcome(ticket)
        return _current(ticket)


def request_update() -> dict:
    """Leave a request for the host. Raises UpdateRefused."""
    with _ticket() as ticket:
        _log_outcome(ticket)
        state = _current(ticket)["state"]
        if state == "off":
            raise UpdateRefused("Updating from the board is turned off on this server.")
        if state == "no_helper":
            raise UpdateRefused("The update helper isn’t set up on this server.")
        if state in ("requested", "running"):
            raise UpdateRefused("An update is already running.")
        path = _request_file()
        try:
            if state == "not_responding":
                path.unlink(missing_ok=True)
            # Empty on purpose: the host never reads it.
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        except FileExistsError:
            raise UpdateRefused("An update has already been requested.") from None
        except OSError:
            raise UpdateRefused("The app can’t write to the update folder. Check the server setup.") from None
        ticket["request"] = {"user": g.user["username"], "at": time.time(),
                             "previous": _host_status().get("started_at", "")}
        activity.record("update.request")
        return _current(ticket)
