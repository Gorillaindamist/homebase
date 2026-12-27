"""Results of playbooks, sent by a connected Ansible server (tools/ansible_callback.py).

Only the latest result of each playbook is kept, host by host. Playbooks with a
schedule are always kept; of the others, PLAYBOOKS_MAX, the ones with a problem first. A playbook that
failed or couldn't reach a host is one card, which closes by itself once it works
on all of them. Runs with --check are shown but never make a card.

A playbook that lists a server's pending updates also makes one card for each server
that waits for security updates or a restart. Other updates are only shown.

An admin can say how often a playbook should run. When it doesn't, that is a card too.
"""

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta

from homebase.common.clock import parse_iso, utcnow_iso
from homebase.common.errors import ValidationError

HOSTS_MAX = 500
PLAYBOOKS_MAX = 100        # per server: this many with a schedule, and this many others
NAME_MAX_LENGTH = 200
HOST_MAX_LENGTH = 100
TASK_MAX_LENGTH = 200
HOSTS_IN_CARD = 50
PACKAGES_MAX = 2000
PACKAGE_MAX_LENGTH = 100
RESULTS = ("ok", "failed", "unreachable")
# How often a playbook can be expected, with two hours to spare for one that starts or ends later.
EXPECTED = {"day": timedelta(days=1, hours=2), "week": timedelta(days=7, hours=2), "month": timedelta(days=31, hours=2)}


def _name(value, what: str, longest: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{what} must be text.")
    return " ".join(value.split())[:longest]


def _count(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 10 ** 9:
        raise ValidationError(f"{what} must be a whole number.")
    return value


def _updates(sent) -> dict:
    if not isinstance(sent, dict) or not isinstance(sent.get("reboot"), bool):
        raise ValidationError("updates need reboot: true or false.")
    clean = {"reboot": sent["reboot"]}
    for kind in ("security", "other"):
        if not isinstance(sent.get(kind), list) or len(sent[kind]) > PACKAGES_MAX:
            raise ValidationError(f"updates.{kind} must list at most {PACKAGES_MAX} packages.")
        clean[kind] = sorted(_name(package, "a package", PACKAGE_MAX_LENGTH) for package in sent[kind])
    return clean


def validate(data: dict) -> dict:
    hosts = data.get("hosts")
    if not isinstance(hosts, dict) or not 1 <= len(hosts) <= HOSTS_MAX:
        raise ValidationError(f"hosts must hold 1 to {HOSTS_MAX} hosts.")
    for flag in ("check", "limited"):
        if not isinstance(data.get(flag), bool):
            raise ValidationError(f"{flag} must be true or false.")
    clean = {}
    for host, entry in hosts.items():
        if not isinstance(entry, dict) or entry.get("result") not in RESULTS:
            raise ValidationError(f"each host needs a result: {', '.join(RESULTS)}.")
        task = entry.get("task")
        clean[_name(host, "a host's name", HOST_MAX_LENGTH)] = {
            "result": entry["result"], "changed": _count(entry.get("changed"), "changed"),
            "task": _name(task, "task", TASK_MAX_LENGTH) if task else ""}
        if entry.get("address"):
            clean[_name(host, "a host's name", HOST_MAX_LENGTH)]["address"] = _name(entry["address"], "a host's address", HOST_MAX_LENGTH)
        if entry.get("updates") is not None and not data["check"]:
            clean[_name(host, "a host's name", HOST_MAX_LENGTH)]["updates"] = {
                **_updates(entry["updates"]), "seen_at": utcnow_iso()}
    return {"playbook": _name(data.get("playbook"), "playbook", NAME_MAX_LENGTH), "check": data["check"],
            "limited": data["limited"], "seconds": _count(data.get("seconds"), "seconds"), "hosts": clean}


def save(conn: sqlite3.Connection, integration_id: int, run: dict) -> None:
    """Keep a run as its playbook's latest result. The caller's transaction."""
    key = (integration_id, run["playbook"], run["check"])
    hosts = run["hosts"]
    row = conn.execute("SELECT hosts, expected FROM integration_runs WHERE integration_id = ? AND playbook = ? "
                          "AND is_check = ?", key).fetchone()
    # With --limit, or stopped halfway by a failure, it says nothing about hosts it didn't get to.
    before = json.loads(row["hosts"]) if row else {}
    for host, entry in hosts.items():
        # It stopped before it got to the updates: what was waiting still is.
        if entry["result"] != "ok" and "updates" not in entry and "updates" in before.get(host, {}):
            entry["updates"] = before[host]["updates"]
    if run["limited"] or any(host["result"] != "ok" for host in hosts.values()):
        hosts = dict(list({**before, **hosts}.items())[-HOSTS_MAX:])
    # shortcut: a run with --limit counts as a run, so it can delay a "didn't run" card by one period.
    conn.execute("INSERT OR REPLACE INTO integration_runs (integration_id, playbook, is_check, hosts, seconds, ran_at, expected) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (*key, json.dumps(hosts), run["seconds"], utcnow_iso(), row["expected"] if row else ""))
    _forget_old(conn, integration_id)


def _forget_old(conn: sqlite3.Connection, integration_id: int) -> None:
    """Keep PLAYBOOKS_MAX of the playbooks without a schedule, newest first. One with an open problem
    goes last: without its result its card would close as if it were fixed."""
    rows = conn.execute("SELECT rowid, is_check, hosts FROM integration_runs WHERE integration_id = ? AND expected = '' "
                        "ORDER BY ran_at DESC, rowid DESC", (integration_id,)).fetchall()
    if len(rows) <= PLAYBOOKS_MAX:
        return
    # shortcut: past PLAYBOOKS_MAX with a problem, the oldest is dropped and its card closes; raise it if that's ever real.
    rows.sort(key=lambda row: row["is_check"] or not _has_problem(json.loads(row["hosts"])))
    conn.executemany("DELETE FROM integration_runs WHERE rowid = ?", [(row["rowid"],) for row in rows[PLAYBOOKS_MAX:]])


def _has_problem(hosts: dict) -> bool:
    return any(entry["result"] != "ok" or any(entry.get("updates", {}).get(kind) for kind in ("security", "reboot"))
               for entry in hosts.values())


def overdue(expected: str, ran_at: str, now: datetime) -> bool:
    return expected in EXPECTED and now - parse_iso(ran_at) > EXPECTED[expected]


def expect(conn: sqlite3.Connection, integration_id: int, playbook: str, expected: str, now: datetime) -> tuple | None:
    """Set how often a playbook should run ('': no matter). Returns (what it was, whether
    "late" changed), or None for an unknown playbook. The caller's transaction."""
    row = conn.execute("SELECT * FROM integration_runs WHERE integration_id = ? AND playbook = ? AND is_check = 0",
                       (integration_id, playbook)).fetchone()
    if row is None:
        return None
    if expected and conn.execute("SELECT COUNT(*) FROM integration_runs WHERE integration_id = ? AND expected != '' "
                                 "AND playbook != ?", (integration_id, playbook)).fetchone()[0] >= PLAYBOOKS_MAX:
        raise ValidationError(f"At most {PLAYBOOKS_MAX} playbooks of one server can have a schedule.")
    late = overdue(expected, row["ran_at"], now)
    conn.execute("UPDATE integration_runs SET expected = ?, late = ? WHERE integration_id = ? AND playbook = ? "
                 "AND is_check = 0", (expected, late, integration_id, playbook))
    return row["expected"], late != bool(row["late"])


def newly_late(conn: sqlite3.Connection, now: datetime) -> list[tuple[int, str]]:
    """(integration, playbook) for each that should have run by now and wasn't marked yet."""
    return [(row["integration_id"], row["playbook"]) for row in conn.execute(
                "SELECT r.* FROM integration_runs r JOIN integrations i ON i.id = r.integration_id "
                "WHERE r.expected != '' AND r.late = 0 AND r.is_check = 0 AND i.paused = 0")
            if overdue(row["expected"], row["ran_at"], now)]


def mark_late(conn: sqlite3.Connection, late: list[tuple[int, str]]) -> None:
    conn.executemany("UPDATE integration_runs SET late = 1 WHERE integration_id = ? AND playbook = ? AND is_check = 0", late)


def latest(conn: sqlite3.Connection, integration_id: int) -> list[dict]:
    """Every playbook's latest result, newest first."""
    return [{"playbook": row["playbook"], "check": bool(row["is_check"]), "seconds": row["seconds"],
             "ran_at": row["ran_at"], "hosts": json.loads(row["hosts"]),
             "expected": row["expected"], "late": bool(row["late"])}
            for row in conn.execute("SELECT * FROM integration_runs WHERE integration_id = ? "
                                    "ORDER BY ran_at DESC, rowid DESC", (integration_id,))]


def updates(runs: list[dict]) -> dict[str, dict]:
    """Each server's pending updates, from whichever playbook looked last."""
    found = {}
    for run in runs:
        for host, entry in run["hosts"].items():
            seen = entry.get("updates")
            if seen and (host not in found or seen["seen_at"] > found[host]["seen_at"]):
                found[host] = seen
    return found


def _waiting(host: str, seen: dict) -> dict:
    """The card for one server. No total: it changes daily, and each change is a comment."""
    parts = []
    if seen["security"]:
        parts.append("Security updates: " + ", ".join(seen["security"])[:3000] + ".")
    if seen["reboot"]:
        parts.append("It needs a restart to finish updates it already installed.")
    what = " and ".join(["security updates"] * bool(seen["security"]) + ["a restart"] * seen["reboot"])
    return {"fingerprint": f"updates:{host}", "severity": "high" if seen["security"] else "medium",
            "title": f"{host} needs {what}",
            "description": "\n\n".join(parts) + "\n\nThis task closes by itself once the playbook that checks for "
                           "updates runs again and finds nothing."}


def _late(run: dict) -> dict:
    # Hashed: a long playbook name would pass the limit for fingerprints.
    return {"fingerprint": f"late:{hashlib.sha256(run['playbook'].encode()).hexdigest()}", "severity": "high",
            "title": f"Playbook {run['playbook']} didn't run"[:200],
            "description": f"It should run every {run['expected']}, and Homebase got its last result at {run['ran_at']}. "
                           "Until it runs again, problems it looks for go unnoticed.\n\nOn the Ansible server, check its "
                           "schedule (cron or a timer) and run it by hand to see any error. This task closes by itself on "
                           "its next result. If it no longer needs to run, change that under Playbooks on the server's "
                           "page in Systems."}


def findings(runs: list[dict]) -> list[dict]:
    found = [_late(run) for run in runs if run["late"]]
    for run in runs:
        bad = {host: entry for host, entry in sorted(run["hosts"].items()) if entry["result"] != "ok"}
        if run["check"] or not bad:
            continue
        lines = [f"- {host}: " + ("couldn't be reached" if entry["result"] == "unreachable" else
                                  f"failed at “{entry['task']}”" if entry["task"] else "failed")
                 for host, entry in bad.items()]
        if len(lines) > HOSTS_IN_CARD:
            lines[HOSTS_IN_CARD:] = [f"and {len(lines) - HOSTS_IN_CARD} more"]
        # shortcut: 50 hosts with very long names and tasks could pass the description limit, so it's cut there.
        text = "\n".join(lines)[:4000]
        found.append({
            "fingerprint": run["playbook"], "severity": "high",
            "title": f"Playbook {run['playbook']} didn't work on every host"[:200],
            "description": f"{text}\n\nAnsible's own output on its server says why. This task closes by itself "
                           "once the playbook works on these hosts."})
    return found + [_waiting(host, seen) for host, seen in sorted(updates(runs).items())
                    if seen["security"] or seen["reboot"]]
