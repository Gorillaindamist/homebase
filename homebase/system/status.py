"""Server status for administrators: sizes, counts, uptime, and an update check.

The update check runs only when an admin asks for it. It sends GitHub the
installed commit id and nothing else, and it never changes the install.
"""

import json
import os
import re
import shutil
import sqlite3
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from homebase.common.clock import iso, parse_iso
from homebase.features import push_keys, workflow

UPDATE_BRANCH = "main"
UPDATE_TIMEOUT_SECONDS = 8
BACKUP_MARKER = "last-backup"   # in the data folder, written by backup.sh
DISK_RESERVE = 1024 ** 3        # free space Homebase wants to keep; warns below twice this
BACKUP_MAX_AGE = timedelta(days=2)
PUSH_PILE_UP = 20               # notifications waiting before it looks stuck
COMMIT_RE = re.compile(r"([0-9a-f]{40})(-dirty)?")

_loaded_at = time.time()


class UpdateCheckError(Exception):
    """GitHub couldn't be asked, or didn't give a usable answer."""


# ---------------------------------------------------------------------------
# Installed version
# ---------------------------------------------------------------------------

def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except (OSError, UnicodeDecodeError):
        return ""


def installed_commit(base: Path) -> Optional[dict]:
    """{"sha", "modified"} of the code in `base`, or None if it can't be told.

    A git clone says so itself (the Docker image gets only HEAD and the refs,
    see .dockerignore). Copies without .git carry a COMMIT file written at
    deploy time (see docs/deployment.md).
    """
    git = base / ".git"
    found = _read(git / "HEAD")
    if found.startswith("ref: "):
        ref = found[5:]
        found = _read(git / ref)
        if not found:
            for line in _read(git / "packed-refs").splitlines():
                sha, _, name = line.partition(" ")
                if name == ref:
                    found = sha
    match = COMMIT_RE.fullmatch(found) or COMMIT_RE.fullmatch(_read(base / "COMMIT"))
    return {"sha": match[1], "modified": bool(match[2])} if match else None


# ---------------------------------------------------------------------------
# Uptime
# ---------------------------------------------------------------------------

def _host_uptime() -> Optional[float]:
    try:
        return float(_read(Path("/proc/uptime")).split()[0])
    except (IndexError, ValueError):
        return None


def _start_ticks() -> Optional[int]:
    """When the process group leader (the gunicorn master) started, in clock
    ticks since boot."""
    try:
        # Fields after the "(name)"; starttime is field 22 of the whole line.
        return int(_read(Path(f"/proc/{os.getpgrp()}/stat")).rpartition(")")[2].split()[19])
    except (IndexError, ValueError):
        return None


def _app_uptime() -> float:
    """Seconds since the app started.

    Measured from the process group leader, which is the gunicorn master, so
    every worker gives the same answer and a replaced worker doesn't reset it.
    """
    host = _host_uptime()
    ticks = _start_ticks()
    if host is not None and ticks is not None:
        return max(0.0, host - ticks / os.sysconf("SC_CLK_TCK"))
    return max(0.0, time.time() - _loaded_at)


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------

def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _card_counts(conn: sqlite3.Connection) -> dict:
    row = conn.execute(
        """
        SELECT COUNT(*) AS stored,
               COALESCE(SUM(deleted_at IS NOT NULL), 0) AS trash,
               COALESCE(SUM(deleted_at IS NULL AND archived_at IS NOT NULL), 0) AS archived
        FROM cards
        """
    ).fetchone()
    # AUTOINCREMENT never reuses an id, so its counter is every card ever made,
    # including those deleted for good.
    sequence = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'cards'").fetchone()
    created = sequence["seq"] if sequence else 0
    by_status = dict.fromkeys(workflow.ordered_statuses(), 0)
    for item in conn.execute(
        "SELECT status, COUNT(*) AS n FROM cards "
        "WHERE deleted_at IS NULL AND archived_at IS NULL GROUP BY status"
    ):
        by_status[item["status"]] = item["n"]
    return {
        "created": created,
        "active": row["stored"] - row["trash"] - row["archived"],
        "by_status": by_status,
        "archived": row["archived"],
        "trash": row["trash"],
        "purged": max(0, created - row["stored"]),
    }


def _services(conn: sqlite3.Connection, data_dir: Path) -> dict:
    """Phone notifications and backups: what runs without anyone watching."""
    def count(sql: str, *args) -> int:
        return conn.execute(sql, args).fetchone()[0]

    # Same format as push.py's timestamps, so the text comparison is a time comparison.
    day_ago = iso(datetime.now(timezone.utc) - timedelta(days=1))
    off = push_keys.disabled_reason()
    return {
        "push_enabled": off is None,
        "push_off_reason": off,
        "devices": count("SELECT COUNT(*) FROM push_subscriptions"),
        "pending": count("SELECT COUNT(*) FROM push_deliveries WHERE status IN ('pending', 'sending')"),
        "failed_24h": count("SELECT COUNT(*) FROM push_deliveries "
                            "WHERE status IN ('failed', 'expired') AND updated_at >= ?", day_ago),
        # backup.sh writes this after each good backup; the copies themselves are on the host.
        "last_backup": _read(data_dir / BACKUP_MARKER) or None,
    }


def _folder_bytes(folder: Path, skip: str) -> int:
    """Every file under the data folder except the `skip` subfolder (the photos, counted apart)."""
    total = 0
    for root, dirs, files in os.walk(folder):
        if root == str(folder) and skip in dirs:
            dirs.remove(skip)
        total += sum(_size(Path(root, name)) for name in files)
    return total


def _disk(conn: sqlite3.Connection, folder: Path) -> Optional[dict]:
    """The disk, and what Homebase has on it: its photos and the rest of its data folder."""
    try:
        usage = shutil.disk_usage(folder)
    except OSError:
        return None
    return {"total_bytes": usage.total, "free_bytes": usage.free,
            "photos_bytes": conn.execute("SELECT COALESCE(SUM(stored_bytes), 0) FROM photos").fetchone()[0],
            "homebase_bytes": _folder_bytes(folder, "photos")}


def warnings(data: dict, https: Optional[dict]) -> list:
    """What makes the Homebase tile yellow, in words for an admin."""
    found = []
    disk = data["disk"]
    if disk and disk["free_bytes"] < 2 * DISK_RESERVE:
        found.append("The disk is nearly full")
    services = data["services"]
    try:
        backup = parse_iso(services["last_backup"] or "")
    except ValueError:
        found.append("No backup has been made yet")
    else:
        if datetime.now(timezone.utc) - backup > BACKUP_MAX_AGE:
            found.append("The last backup is more than two days old")
    if https and https["expires_soon"]:
        found.append("The HTTPS certificate expires soon")
    if not services["push_enabled"]:
        found.append("Phone notifications are off")
    elif services["pending"] >= PUSH_PILE_UP:
        found.append("Phone notifications are piling up")
    return found


def collect(conn: sqlite3.Connection, database_path: Path) -> dict:
    host = _host_uptime()
    return {
        "disk": _disk(conn, database_path.parent),
        # The write-ahead log holds recent changes, so it counts as database.
        "database_bytes": sum(_size(database_path.with_name(database_path.name + suffix))
                              for suffix in ("", "-wal", "-shm")),
        "cards": _card_counts(conn),
        "services": _services(conn, database_path.parent),
        "app_uptime_seconds": int(_app_uptime()),
        "app_instance": _start_ticks(),   # changes when the app restarts
        "host_uptime_seconds": None if host is None else int(host),
    }


# ---------------------------------------------------------------------------
# Update check
# ---------------------------------------------------------------------------

def _github(path: str) -> dict:
    request = urllib.request.Request(
        "https://api.github.com" + path,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "homebase"},
    )
    with urllib.request.urlopen(request, timeout=UPDATE_TIMEOUT_SECONDS) as response:
        return json.load(response)


def check_for_update(commit: Optional[dict], repo: str) -> dict:
    """Compare the installed commit with the repo's main branch.

    "state" is current, behind, unpublished (GitHub doesn't have the installed
    commit), unknown (no installed commit recorded) or disabled.
    """
    if not repo:
        return {"state": "disabled"}
    result = {"repo_url": f"https://github.com/{repo}", "branch": UPDATE_BRANCH}
    if commit is None:
        return {**result, "state": "unknown"}
    span = f"{commit['sha']}...{UPDATE_BRANCH}"
    try:
        # Page 2 leaves out the file diffs, which can be large; the counts stay.
        data = _github(f"/repos/{repo}/compare/{span}?per_page=1&page=2")
        missing, extra = int(data["ahead_by"]), int(data["behind_by"])
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {**result, "state": "unpublished"}
        if error.code in (403, 429):
            raise UpdateCheckError("GitHub is limiting requests. Try again in an hour.") from error
        raise UpdateCheckError(f"GitHub answered with an error ({error.code}).") from error
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise UpdateCheckError("Could not reach GitHub. Check the server's internet access.") from error
    return {
        **result,
        "state": "behind" if missing else "current",
        "missing_commits": missing,   # on main, not in this install
        "extra_commits": extra,       # in this install, not on main
        "compare_url": f"https://github.com/{repo}/compare/{span}",
    }
