"""Activity log: who changed which card or category, and how.

One JSON object per line in `activity.log` (next to the database unless
ACTIVITY_LOG_PATH says otherwise), for example:

    {"ts": "2026-11-30T23:10:04Z", "user": "local-ai", "via": "api-key:local-ai",
     "action": "card.update", "card_id": 7, "title": "Ship the report",
     "changes": {"status": ["todo", "done"]}}

Size cap: the live file plus one rotated copy (`activity.log.1`), each kept
under half of ACTIVITY_LOG_MAX_BYTES, so the pair never exceeds the cap
(20 MB by default). When the live file would grow past its half, it replaces
`activity.log.1` and a fresh file starts; the oldest half is dropped.

The app runs several gunicorn worker processes, so every write holds an
exclusive lock (flock on `activity.log.lock`) while it checks the size,
rotates and appends. A failed write is reported on the app log and never
fails the request that made the change; only deleting for good checks that it worked.
"""

import fcntl
import json
import logging
import os
from pathlib import Path
from typing import Optional

from flask import current_app, g, has_app_context

from homebase import config
from homebase.common.clock import utcnow_iso

logger = logging.getLogger("homebase")

# Card fields that never carry a user-visible change.
_IGNORED_FIELDS = {"id", "created_at", "updated_at", "created_by", "creator_name", "comment_count",
                   "watcher_ids"}


def actor_key() -> Optional[str]:
    """The name of the API key making this change, if it says more than the account's name."""
    user = g.get("user") if has_app_context() else None
    name = user["api_key_name"] if user and "api_key_name" in user.keys() else None
    return name if name and name.casefold() != user["username"].casefold() else None


def log_path() -> Path:
    return Path(current_app.config["ACTIVITY_LOG_PATH"])


def _actor() -> dict:
    user = g.get("user")
    if not user:
        return {"user": None, "via": None}
    keys = user.keys()
    if "api_key_name" in keys and user["api_key_name"] is not None:
        via = "api-key:" + user["api_key_name"]
    else:
        via = "browser"
    return {"user": user["username"], "via": via}


def card_changes(before: dict, after: dict) -> dict:
    """{field: [old, new]} for every field that differs."""
    return {
        field: [before.get(field), after.get(field)]
        for field in sorted(set(before) | set(after))
        if field not in _IGNORED_FIELDS and not field.startswith("automation_")
        and before.get(field) != after.get(field)
    }


def epic_returned(before: Optional[dict], after: dict) -> dict:
    """The `changes` to log if restoring a card brought its archived epic back too."""
    was = (before or {}).get("epic_archived_at")
    return {"changes": {"epic_archived_at": [was, None]}} if was and not after["epic_archived_at"] else {}


def record(action: str, **details) -> bool:
    """Append one entry. Never raises; False if it couldn't be written."""
    entry = {"ts": utcnow_iso(), **_actor(), "action": action, **details}
    try:
        _append(log_path(), json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    except Exception:
        logger.exception("Could not write activity log entry: %s", action)
        return False
    return True


def recent(limit: int) -> list[dict]:
    """Newest `limit` entries, newest first, from the live and rotated files."""
    path = log_path()
    out: list[dict] = []
    for source in (path, path.with_name(path.name + ".1")):
        for raw in _lines_backwards(source):
            if len(out) >= limit:
                return out
            try:
                entry = json.loads(raw)
            except ValueError:
                continue  # e.g. a line still being written
            if isinstance(entry, dict):
                out.append(entry)
    return out


def _lines_backwards(path: Path, chunk_size: int = 64 * 1024):
    """Yield a file's lines from last to first without reading it all."""
    try:
        handle = open(path, "rb")
    except FileNotFoundError:
        return
    with handle:
        handle.seek(0, os.SEEK_END)
        position = handle.tell()
        tail = b""
        while position > 0:
            step = min(chunk_size, position)
            position -= step
            handle.seek(position)
            block = handle.read(step) + tail
            lines = block.split(b"\n")
            tail = lines.pop(0)  # may continue in the previous chunk
            for line in reversed(lines):
                if line.strip():
                    yield line.decode("utf-8", errors="replace")
        if tail.strip():
            yield tail.decode("utf-8", errors="replace")


def _append(path: Path, line: str) -> None:
    data = line.encode("utf-8")
    half = config.ACTIVITY_LOG_MAX_BYTES // 2
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                size = 0
            if size and size + len(data) > half:
                os.replace(path, path.with_name(path.name + ".1"))
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, data)
            finally:
                os.close(fd)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
