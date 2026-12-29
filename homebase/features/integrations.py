"""Integrations: the tools an admin connected on the Systems page.

The checks themselves run in the checks container (system/checks.py). Here is the
web app's side: the list, handing out the work, and taking in the reports. A
tool's key is sealed on arrival (common/sealed.py) together with the tool and its
address, so the web app can neither read it back nor have it sent anywhere else.

A report only ever counts for its own integration: source, system, address and
owner come from this table, never from the container.
"""

import ipaddress
import json
import logging
import re
import secrets
import socket
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from werkzeug.security import generate_password_hash

from homebase import config, database
from homebase.common import sealed
from homebase.common.clock import iso, utcnow_iso
from homebase.common.errors import ConflictError, ValidationError
from homebase.common.exchange import read_json, write
from homebase.features import api_keys, automation, jobs, playbooks
from homebase.tools import TOOLS

logger = logging.getLogger("homebase")

ACCOUNT = "integrations"    # owns the cards until someone accepts them
SECRET_MAX_LENGTH = 1000
NAME_MAX_LENGTH = 40
DEVICES_MAX = 1000
EVERY_MAX = 24 * 60         # minutes
REPORT_EVERY_MAX = 31 * 24 * 60   # for a tool that reports by itself; 0: no matter
ALIVE_SECONDS = 120
LOOK_WITHIN = timedelta(minutes=15)
HOSTNAME = re.compile(r"[a-z0-9]([a-z0-9.-]{0,61}[a-z0-9])?")
WITH_PORT = re.compile(r"(?:\[([0-9a-f:.]+)\]|([^:\[\]]+)):([0-9]{1,5})")
URL_MAX_LENGTH = 90         # "web <address>" is a source (automation.SOURCE_MAX_LENGTH)
URL_PATH = re.compile(r"[A-Za-z0-9/._~!$&'()*+,;=:@%-]*")
TOKEN = re.compile(r"[0-9a-f]{32}")


# ------------------------------------------------------------------ the container

def running() -> bool:
    try:
        return time.time() - (config.CHECKS_DIR / "alive").stat().st_mtime < ALIVE_SECONDS
    except OSError:
        return False


def _seal(tool: str, address: str, secret: str) -> str:
    try:
        public = (config.CHECKS_DIR / "public.pem").read_bytes()
    except OSError:
        raise ConflictError("The checks container isn't running. On the server, run: docker compose up -d") from None
    return sealed.seal(public, {"tool": tool, "address": address, "secret": secret})


def hand_out(conn: sqlite3.Connection) -> None:
    """Bring jobs.json in line with the table."""
    if not config.CHECKS_DIR.is_dir():
        return   # no checks container here
    jobs = {str(row["id"]): {"sealed": row["sealed"], "every": row["every"], "paused": bool(row["paused"])}
            for row in conn.execute("SELECT * FROM integrations ORDER BY id") if not TOOLS[row["tool"]].REPORTS}
    path = config.CHECKS_DIR / "jobs.json"
    if read_json(path) != jobs:
        write(path, jobs)


# --------------------------------------------------------------------- validation

def _address(value, tool: str) -> str:
    if TOOLS[tool].ADDRESS == "url":
        return _url(value)
    text = value.strip().lower() if isinstance(value, str) else ""
    with_port = WITH_PORT.fullmatch(text) if TOOLS[tool].ADDRESS == "port" else None
    if with_port:
        host, port = _address(with_port[1] or with_port[2], tool), int(with_port[3])
        if not 1 <= port <= 65535:
            raise ValidationError("the port must be from 1 to 65535.")
        return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        pass
    if not HOSTNAME.fullmatch(text):
        raise ValidationError("address must be an IP address or a host name, without http:// or a port.")
    return text


def _url(value) -> str:
    """http(s)://host[:port][/path]. Nothing that could hold a password: everyone who sees Systems sees it."""
    text = value.strip() if isinstance(value, str) else ""
    kind, _, rest = text.partition("://")
    host, slash, path = rest.partition("/")
    if kind.lower() not in ("http", "https") or not URL_PATH.fullmatch(path):
        raise ValidationError("address must look like http://192.168.1.2:8080/health, without ?, # or a password.")
    host = _address(host[1:-1] if host.startswith("[") and host.endswith("]") else host, "server")
    if host.count(":") > 1 and not host.startswith("["):   # an IPv6 address
        host = f"[{host}]"
    url = f"{kind.lower()}://{host}{slash}{path}"
    if len(url) > URL_MAX_LENGTH:
        raise ValidationError(f"address must be at most {URL_MAX_LENGTH} characters.")
    return url


def _name(conn, value, address: str, row_id: int | None, tool: str) -> str:
    """A name of its own ('': the tool's). With the address it is how a system is told apart."""
    if not isinstance(value, str) or len(value.strip()) > NAME_MAX_LENGTH:
        raise ValidationError(f"name must be text of at most {NAME_MAX_LENGTH} characters.")
    name = " ".join(value.split())
    for other in conn.execute("SELECT * FROM integrations WHERE address = ?", (address,)):
        if other["id"] != row_id and label(other).casefold() == (name or TOOLS[tool].NAME).casefold():
            raise ValidationError(f"{label(other)} at {address} is already connected.")
    return name


def _secret(value) -> str:
    if not isinstance(value, str) or len(value) > SECRET_MAX_LENGTH:
        raise ValidationError(f"secret must be text of at most {SECRET_MAX_LENGTH} characters.")
    return value


def _slug(name) -> str:
    """What stands in for the address of a tool without one. Stays when it's renamed."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") if isinstance(name, str) else ""
    if not slug:
        raise ValidationError("Give it a name, with letters or digits.")
    return slug[:NAME_MAX_LENGTH].strip("-")


def _every(value, tool: str) -> int:
    least, most = (0, REPORT_EVERY_MAX) if TOOLS[tool].REPORTS else (1, EVERY_MAX)
    if isinstance(value, bool) or not isinstance(value, int) or not least <= value <= most:
        raise ValidationError(f"every must be minutes, from {least} to {most}.")
    return value


def _owner(conn, value) -> int:
    if (isinstance(value, bool) or not isinstance(value, int)
            or conn.execute("SELECT 1 FROM users WHERE id = ? AND active = 1 AND role != 'dashboard'", (value,)).fetchone() is None):
        raise ValidationError("owner must be the id of an active user.")
    return value


def _tool(value) -> str:
    if not isinstance(value, str) or value not in TOOLS:
        raise ValidationError(f"tool must be one of: {', '.join(TOOLS)}.")
    return value


# ------------------------------------------------------------------------ changes

def label(row) -> str:
    return row["name"] or TOOLS[row["tool"]].NAME


def get(conn: sqlite3.Connection, integration_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM integrations WHERE id = ?", (integration_id,)).fetchone()
    return dict(row) if row else None


def create(conn: sqlite3.Connection, data: dict) -> dict:
    tool, address = _tool(data.get("tool")), data.get("address")
    address = _slug(data.get("name")) if TOOLS[tool].ADDRESS == "none" else _address(address, tool)
    every, owner = _every(data.get("every", 5), tool), _owner(conn, data.get("owner"))
    text = "" if TOOLS[tool].REPORTS else _seal(tool, address, _secret(data.get("secret", "")))
    with database.transaction(conn):
        if conn.execute("SELECT 1 FROM integrations WHERE tool = ? AND address = ?", (tool, address)).fetchone():
            raise ValidationError(f"{TOOLS[tool].NAME} {address} is already connected.")
        name = _name(conn, data.get("name", ""), address, None, tool)
        new_id = conn.execute(
            "INSERT INTO integrations (tool, address, name, sealed, every, owner_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (tool, address, name, text, every, owner, utcnow_iso())).lastrowid
        _account(conn)
    hand_out(conn)
    return get(conn, new_id)


def update(conn: sqlite3.Connection, row: dict, data: dict) -> tuple[dict, tuple | None]:
    """Change the name, the key, how often, who is told, or pause it. Another address is another integration.
    Returns (the new row, (report, result) for the log if resuming it looked at its playbooks)."""
    unknown = set(data) - {"name", "secret", "every", "owner", "paused"}
    if not data or unknown:
        raise ValidationError("Provide name, secret, every, owner or paused.")
    new = dict(row)
    if "secret" in data:
        new["sealed"] = _seal(row["tool"], row["address"], _secret(data["secret"]))
        new["error"] = ""
    if "every" in data:
        new["every"] = _every(data["every"], row["tool"])
    if "owner" in data:
        new["owner_id"] = _owner(conn, data["owner"])
    if "paused" in data:
        if not isinstance(data["paused"], bool):
            raise ValidationError("paused must be true or false.")
        new["paused"] = int(data["paused"])
    applied = None
    with database.transaction(conn):
        if "name" in data:
            new["name"] = _name(conn, data["name"], row["address"], row["id"], row["tool"])
            conn.executemany("UPDATE automation_systems SET system = ? WHERE source = ?",
                             [(label(new), s) for s in _sources(row)])
        conn.execute("UPDATE integrations SET name = ?, sealed = ?, every = ?, owner_id = ?, paused = ?, error = ? "
                     "WHERE id = ?", (new["name"], new["sealed"], new["every"], new["owner_id"], new["paused"], new["error"], row["id"]))
        if new["paused"]:   # it won't report, and that's fine
            conn.executemany("DELETE FROM automation_sources WHERE source = ?", [(s,) for s in _sources(row)])
        elif row["paused"]:
            applied = _catch_up(conn, new)
        if TOOLS[row["tool"]].REPORTS and not new["paused"]:
            _expect(conn, new, resumed=bool(row["paused"]))
    hand_out(conn)
    return get(conn, row["id"]), applied


# ------------------------------------------- servers an Ansible server knows about

def hosts_at(conn: sqlite3.Connection, ansible: dict, name: str) -> set[str]:
    """The hosts of its inventory that are at this name or address."""
    try:
        addresses = {found[4][0] for found in socket.getaddrinfo(name, None)}
    except OSError:   # not a name this server can look up
        addresses = set()
    return {host for host, address in _hosts(conn, ansible).items() if address == name or address in addresses}


def _hosts(conn: sqlite3.Connection, ansible: dict) -> dict[str, str]:
    """{host: address} in its inventory: what its checker sent, else what its playbooks' results said (newest first)."""
    found = json.loads(ansible["hosts"])
    if not found:
        for run in sorted(playbooks.latest(conn, ansible["id"]), key=lambda run: run["ran_at"], reverse=True):
            for host, entry in run["hosts"].items():
                if entry.get("address"):
                    found.setdefault(host, entry["address"])
    clean = {}
    for host, address in found.items():
        try:
            clean[host] = _address(address, "server")
        except ValidationError:
            pass   # nothing Homebase could connect to
    return clean


def watch(conn: sqlite3.Connection, ansible: dict, names, owner: int) -> list[dict]:
    """Check these hosts of its inventory as servers, wherever they move. Returns the new rows."""
    hosts = _hosts(conn, ansible)
    if not isinstance(names, list) or not names or not all(isinstance(name, str) and name in hosts for name in names):
        raise ValidationError("hosts must list servers this Ansible server sent an address of.")
    made = []
    for name in dict.fromkeys(names):
        if conn.execute("SELECT 1 FROM integrations WHERE tool = 'server' AND address = ?", (hosts[name],)).fetchone():
            continue   # one machine under two names
        row = create(conn, {"tool": "server", "address": hosts[name], "name": name[:NAME_MAX_LENGTH], "owner": owner})
        conn.execute("UPDATE integrations SET follows = ?, follows_id = ? WHERE id = ?", (name, ansible["id"], row["id"]))
        conn.commit()
        made.append(row)
    return made


def follow(conn: sqlite3.Connection, ansible: dict) -> list[tuple[str, str, str]]:
    """Give each server watched for this Ansible server the address it has there now. An address that went to
    another host leaves the old one unwatched: nothing is known about where that is. Returns (name, was, now)."""
    ansible = get(conn, ansible["id"])
    watched = conn.execute("SELECT * FROM integrations WHERE follows_id = ? AND follows != ''", (ansible["id"],)).fetchall()
    if not watched:
        return []
    hosts = _hosts(conn, ansible)
    # Not to an address that is taken: by a connection of your own, or by a host that really is there.
    stale = {row["address"] for row in watched if hosts.get(row["follows"]) != row["address"]}
    taken = {row["address"] for row in conn.execute("SELECT address FROM integrations WHERE tool = 'server'")} - stale
    moved = []
    for row in watched:
        address = hosts.get(row["follows"], row["address"])
        if address != row["address"] and address not in taken:
            taken.add(address)
            moved.append(dict(row))
    if not moved:
        return []
    sealed_ = {row["id"]: _seal("server", hosts[row["follows"]], "") for row in moved}
    with database.transaction(conn):
        for row in moved:   # first out of each other's way
            report = automation.validate_report(conn, {"source": _sources(row)[0], "findings": [], "complete": True,
                                                       "close_fixed": True, "owner": _told(conn, row)})
            automation.apply_report(conn, report, _account(conn))   # what was wrong at the old address says nothing now
            for table in ("automation_sources", "automation_systems"):
                conn.execute(f"DELETE FROM {table} WHERE source = ?", (_sources(row)[0],))
            conn.execute("UPDATE integrations SET address = ? WHERE id = ?", (f"moving {row['id']}", row["id"]))
        for row in moved:
            address = hosts[row["follows"]]
            gone = conn.execute("SELECT * FROM integrations WHERE tool = 'server' AND address = ?", (address,)).fetchone()
            if gone:
                _forget(conn, dict(gone))
            conn.execute("UPDATE integrations SET address = ?, sealed = ?, error = '' WHERE id = ?", (address, sealed_[row["id"]], row["id"]))
            (config.CHECKS_DIR / "reports" / f"{row['id']}.json").unlink(missing_ok=True)   # about the old address
    hand_out(conn)
    return [(label(row), row["address"], hosts[row["follows"]]) for row in moved]


def _catch_up(conn: sqlite3.Connection, row: dict) -> tuple[dict, dict] | None:
    """Resumed: results kept coming while it was paused, and no card followed them. The caller's transaction."""
    if not TOOLS[row["tool"]].RUNS or not playbooks.latest(conn, row["id"]):
        return None
    late = playbooks.newly_late(conn, datetime.now(timezone.utc))
    playbooks.mark_late(conn, [run for run in late if run[0] == row["id"]])
    return _report_runs(conn, row)


def _expect(conn: sqlite3.Connection, row: dict, resumed: bool) -> None:
    """How often it should report applies now, not only from its next report. The caller's transaction."""
    [source] = _sources(row)
    conn.execute("DELETE FROM automation_sources WHERE source = ?", (source,))
    if row["every"]:
        conn.execute("INSERT INTO automation_sources (source, reported_at, expect_within, reporter_id, owner_id) "
                     "SELECT source, CASE WHEN ? THEN ? ELSE reported_at END, ?, ?, ? FROM automation_systems WHERE source = ?",
                     (resumed, utcnow_iso(), _within(row), _account(conn), _told(conn, row), source))


def _within(row: dict) -> int | None:
    """Minutes it may be quiet, with some to spare: a job doesn't take equally long each time."""
    return row["every"] + max(15, row["every"] // 10) if row["every"] else None


def remove(conn: sqlite3.Connection, row: dict) -> None:
    """Forget the integration and its key. Cards it made stay."""
    with database.transaction(conn):
        _forget(conn, row)
    hand_out(conn)


def _forget(conn: sqlite3.Connection, row: dict) -> None:
    conn.execute("DELETE FROM integrations WHERE id = ?", (row["id"],))
    conn.execute("DELETE FROM api_keys WHERE id IN (?, ?)", (row["api_key_id"], row["look_key_id"]))
    for table in ("automation_sources", "automation_systems"):
        conn.executemany(f"DELETE FROM {table} WHERE source = ?", [(s,) for s in _sources(row)])


def _sources(row: dict) -> list[str]:
    tool = TOOLS[row["tool"]]
    return [f"{kind} {row['address']}" for kind in (*tool.SOURCES, tool.RUNS, tool.REPORTS) if kind]


def _told(conn, row: dict) -> int:
    """Who gets the alerts: the owner, or an admin once that account is closed."""
    if conn.execute("SELECT 1 FROM users WHERE id = ? AND active = 1 AND role != 'dashboard'", (row["owner_id"],)).fetchone():
        return row["owner_id"]
    return conn.execute("SELECT MIN(id) FROM users WHERE role = 'admin' AND active = 1").fetchone()[0]


def reported(conn, card_id: int) -> bool:
    """Whether a connected tool made this card. Only an admin may silence those: Systems is admin-only too."""
    return conn.execute("SELECT 1 FROM cards JOIN users ON users.id = cards.created_by "
                        "WHERE cards.id = ? AND users.username = ?", (card_id, ACCOUNT)).fetchone() is not None


def _account(conn) -> int:
    """The account that reports: alerts never ring for your own account. Nobody can sign in with it."""
    row = conn.execute("SELECT id FROM users WHERE username = ?", (ACCOUNT,)).fetchone()
    if row:
        return row["id"]
    return conn.execute(
        "INSERT INTO users (username, password_hash, role, created_at, name, email) VALUES (?, ?, 'user', ?, ?, '')",
        (ACCOUNT, generate_password_hash(secrets.token_urlsafe(32)), utcnow_iso(), "Integrations")).lastrowid


# -------------------------------------------------------------------------- tests

def start_test(data: dict) -> str:
    """Have the container try these settings once; returns the token to ask for the answer with."""
    tool = _tool(data.get("tool"))
    if TOOLS[tool].REPORTS:
        raise ValidationError("Nothing to test: it reports by itself.")
    text = _seal(tool, _address(data.get("address"), tool), _secret(data.get("secret", "")))
    if not running():
        raise ConflictError("The checks container isn't running. On the server, run: docker compose up -d")
    token = secrets.token_hex(16)
    write(config.CHECKS_DIR / "tests" / f"{token}.json", {"sealed": text})
    return token


def test_result(token: str) -> dict | None:
    """{"error", "problems", "facts"}, once; None while there is no answer (yet)."""
    path = config.CHECKS_DIR / "results" / f"{token}.json"
    if not TOKEN.fullmatch(token) or not path.exists():
        return None
    result = read_json(path) or {"error": "The answer could not be read."}
    path.unlink(missing_ok=True)
    reports = result.get("reports", {}).values()
    return {"error": result.get("error", ""),
            "problems": [finding["title"] for report in reports for finding in report["findings"]],
            "facts": [fact for report in reports for fact in report["facts"]]}


# ------------------------------------------------------------------------ reports

def take_in(conn: sqlite3.Connection) -> int:
    """Apply the reports that are waiting. Returns how many."""
    taken = 0
    for path in sorted((config.CHECKS_DIR / "reports").glob("*.json")):
        row = get(conn, int(path.stem)) if path.stem.isdecimal() else None
        if row and not row["paused"]:
            error = _apply(conn, row, read_json(path) or {"error": "Its report could not be read."})
            if error != row["error"]:
                conn.execute("UPDATE integrations SET error = ? WHERE id = ?", (error, row["id"]))
                conn.commit()
            taken += 1
        # Last: after a crash the same report is applied again, which changes nothing.
        path.unlink(missing_ok=True)
    return taken


def _devices(sent: list) -> list[dict]:
    """Only the fields the page shows, as short texts: a device chooses its own name."""
    return [{**{field: str(device[field])[:100] for field in ("mac", "name", "ip", "vendor")},
             "dhcp": device["dhcp"] is True, "reserved": device["reserved"] is True} for device in sent[:DEVICES_MAX]]


def _apply(conn, row: dict, result: dict) -> str:
    if "error" in result:
        return str(result["error"])[:300]
    owner = _told(conn, row)
    tool = TOOLS[row["tool"]]
    try:
        for kind in tool.SOURCES:
            if kind not in result["reports"]:
                continue
            sent = result["reports"][kind]
            findings = sent["findings"]
            if row["name"]:   # the container knows only the address
                findings = [{**found, "title": found["title"].replace(
                    f"[{row['address']}]", f"[{row['name']} {row['address']}]")} for found in findings]
            report = automation.validate_report(conn, {
                "findings": findings, "complete": sent["complete"], "facts": sent["facts"],
                "source": f"{kind} {row['address']}", "system": label(row), "address": row["address"],
                "owner": owner, "close_fixed": True,
                # Three missed rounds, and never on one slow one.
                "expect_within": max(15, 3 * row["every"]) if kind == tool.SOURCES[0] else None})
            with database.transaction(conn):
                applied = automation.apply_report(conn, report, _account(conn))
                if "devices" in sent:
                    conn.execute("UPDATE integrations SET devices = ? WHERE id = ?",
                                 (json.dumps(_devices(sent["devices"])), row["id"]))
            automation.log_report(conn, report, applied, user=ACCOUNT, via="checks")
    except (ValidationError, KeyError, TypeError, AttributeError) as exc:
        logger.warning("Integration %s sent a bad report: %s", row["id"], exc)
        return "Its last report was not valid."
    return ""


# --------------------------------------------------------------- playbook results

def new_key(conn: sqlite3.Connection, row: dict) -> str:
    """A key for the tool to send its results with. The one before stops working."""
    if not (TOOLS[row["tool"]].RUNS or TOOLS[row["tool"]].REPORTS):
        raise ValidationError("This tool doesn't send results.")
    with database.transaction(conn):
        conn.execute("DELETE FROM api_keys WHERE id = ?", (row["api_key_id"],))
        token = api_keys.add_key(conn, _account(conn), f"{TOOLS[row['tool']].NAME} {row['address']}"[:50], api_keys.RUNS)
        conn.execute("UPDATE integrations SET api_key_id = (SELECT id FROM api_keys WHERE token_hash = ?) WHERE id = ?",
                     (api_keys.hash_token(token), row["id"]))
    return token


def look(conn: sqlite3.Connection, row: dict) -> str:
    """A key with which the Ansible server may say once, within LOOK_WITHIN, what projects it has. Its own key stays."""
    if not TOOLS[row["tool"]].RUNS:
        raise ValidationError("Only an Ansible server has projects.")
    with database.transaction(conn):
        _end_look(conn, row["id"])
        token = api_keys.add_key(conn, _account(conn), f"Look at {row['address']}"[:50], api_keys.RUNS)
        conn.execute("UPDATE integrations SET found = '', look_at = ?, look_key_id = (SELECT id FROM api_keys WHERE token_hash = ?) WHERE id = ?",
                     (utcnow_iso(), api_keys.hash_token(token), row["id"]))
    return token


def _end_look(conn: sqlite3.Connection, integration_id: int) -> None:
    conn.execute("DELETE FROM api_keys WHERE id = (SELECT look_key_id FROM integrations WHERE id = ?)", (integration_id,))


def take_found(conn: sqlite3.Connection, key_id: int, data: dict) -> dict:
    """{"projects"}: what it found (tools/ansible_look.py). LookupError unless this key is for that, and in time."""
    with database.transaction(conn):   # IMMEDIATE: the key works once
        row = conn.execute("SELECT * FROM integrations WHERE look_key_id = ? AND look_at > ?",
                           (key_id, iso(datetime.now(timezone.utc) - LOOK_WITHIN))).fetchone()
        if row is None:
            raise LookupError
        projects = TOOLS[row["tool"]].validate_found(data.get("projects"))
        conn.execute("UPDATE integrations SET found = ? WHERE id = ?", (json.dumps(projects), row["id"]))
        _end_look(conn, row["id"])
    return dict(row)


def of_key(conn: sqlite3.Connection, key_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM integrations WHERE api_key_id = ?", (key_id,)).fetchone()
    return dict(row) if row else None


def take_run(conn: sqlite3.Connection, row: dict, data: dict) -> tuple[dict, dict] | None:
    """Keep a playbook's result and bring its cards in line. Returns (report, result) for the log."""
    run = playbooks.validate(data)
    started_by = data.get("request")   # a job Homebase asked for (jobs.py)
    if started_by is not None and (isinstance(started_by, bool) or not isinstance(started_by, int)):
        raise ValidationError("request must be a request's id.")
    messages = jobs.validate_messages(data.get("messages", []))
    with database.transaction(conn):
        row = get(conn, row["id"])   # again under the lock: it may just have been resumed, or deleted
        if row is None:
            return None
        playbooks.save(conn, row["id"], run)
        if started_by is not None:
            jobs.attach_run(conn, row["id"], started_by, run, messages)
        return None if row["paused"] else _report_runs(conn, row)


def take_report(conn: sqlite3.Connection, row: dict, data: dict) -> tuple[dict, dict] | None:
    """{"exit_code"}: 0 is good. Returns (report, result) for the log."""
    code = data.get("exit_code")
    if isinstance(code, bool) or not isinstance(code, int) or not 0 <= code <= 255:
        raise ValidationError("exit_code must be a whole number from 0 (it worked) to 255.")
    [source] = _sources(row)
    with database.transaction(conn):
        row = get(conn, row["id"])   # again under the lock: it may just have been resumed, or deleted
        if row is None or row["paused"]:
            return None
        report = automation.validate_report(conn, {
            "findings": [{"fingerprint": "failed", "severity": "high", "title": f"[{label(row)}] failed",
                          "description": f"Its last run ended with exit code {code}. Look at its own output or log.\n\n"
                                         "This task closes by itself the next time it works."}] if code else [],
            "complete": True, "close_fixed": True, "facts": [["Last run", f"Failed (exit code {code})" if code else "Worked"]],
            "source": source, "system": label(row), "address": row["address"],
            "owner": _told(conn, row), "expect_within": _within(row)})
        return report, automation.apply_report(conn, report, _account(conn))


def _report_runs(conn: sqlite3.Connection, row: dict) -> tuple[dict, dict]:
    """Bring the cards in line with every playbook's latest result. The caller's transaction."""
    found = playbooks.findings(playbooks.latest(conn, row["id"]))
    report = automation.validate_report(conn, {
        # Not complete when cut off: what didn't fit isn't fixed.
        "findings": found[:automation.FINDINGS_MAX], "complete": len(found) <= automation.FINDINGS_MAX,
        "close_fixed": True,
        "source": f"{TOOLS[row['tool']].RUNS} {row['address']}", "system": label(row), "address": row["address"],
        "owner": _told(conn, row)})
    return report, automation.apply_report(conn, report, _account(conn))


def expect_run(conn: sqlite3.Connection, row: dict, data: dict) -> tuple[str, tuple | None]:
    """Set how often a playbook should run. Returns (what it was, (report, result) for the log if cards changed)."""
    playbook, expected = data.get("playbook"), data.get("expected")
    if not isinstance(expected, str) or expected not in ("", *playbooks.EXPECTED):
        raise ValidationError(f"expected must be one of: {', '.join(playbooks.EXPECTED)}, or empty.")
    with database.transaction(conn):
        row = get(conn, row["id"]) or row   # again under the lock: it may just have been resumed
        changed = playbooks.expect(conn, row["id"], playbook, expected, datetime.now(timezone.utc)) \
            if isinstance(playbook, str) else None
        if changed is None:
            raise ValidationError("playbook must be one this server sent a result of.")
        before, late_changed = changed
        return before, _report_runs(conn, row) if late_changed and not row["paused"] else None


def flag_late(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    """Add a card for each playbook that should have run by now and didn't. Returns how many."""
    now = now or datetime.now(timezone.utc)
    if not playbooks.newly_late(conn, now):
        return 0   # the usual case: nothing to write, so don't wait for the write lock
    done = []
    with database.transaction(conn):
        late = playbooks.newly_late(conn, now)   # again under the lock: a result may just have arrived
        playbooks.mark_late(conn, late)
        for integration_id in {integration_id for integration_id, _ in late}:
            done.append(_report_runs(conn, get(conn, integration_id)))
    for report, applied in done:
        automation.log_report(conn, report, applied, user=ACCOUNT, via="checks")
    return len(late)


# ------------------------------------------------------------------- Systems page

def with_systems(conn: sqlite3.Connection, systems: list[dict]) -> list[dict]:
    """The systems that report (automation.list_systems), plus `integration` on those
    connected here, and the ones connected here that haven't reported yet."""
    found = {(system["system"], system["address"]): {**system, "integration": None} for system in systems}
    for row in conn.execute("SELECT i.*, k.last_used_at, COALESCE(NULLIF(u.name, ''), u.username) AS owner FROM integrations i "
                            "JOIN users u ON u.id = i.owner_id LEFT JOIN api_keys k ON k.id = i.api_key_id ORDER BY i.id"):
        key = (label(row), row["address"])
        system = found.setdefault(key, {"system": key[0], "address": key[1], "state": "waiting", "reported_at": "",
                                        "checks": [], "findings": []})
        system["integration"] = {"id": row["id"], "tool": row["tool"], "name": row["name"], "every": row["every"], "owner_id": row["owner_id"],
                                 "owner": row["owner"], "paused": bool(row["paused"]), "error": row["error"],
                                 "devices": json.loads(row["devices"]), "follows": row["follows"]}
        if TOOLS[row["tool"]].REPORTS:
            system["integration"].update(connected=bool(row["last_used_at"]), reports=True)
        if TOOLS[row["tool"]].RUNS:   # connected: its key was used at least once
            runs = playbooks.latest(conn, row["id"])
            system["integration"].update(connected=bool(row["last_used_at"]), runs=runs, updates=playbooks.updates(runs),
                                         guests=playbooks.guest_names(runs), hosts=_hosts(conn, dict(row)),
                                         jobs=json.loads(row["jobs"]), asked_at=row["asked_at"], requests=jobs.recent(conn, row),
                                         scripts_old=bool(row["asked_at"]) and row["scripts"] < TOOLS[row["tool"]].VERSION)
        if row["paused"]:
            system["state"] = "paused"
        elif row["error"]:
            system["state"] = "silent"
    return [found[key] for key in sorted(found, key=lambda key: (key[0].lower(), key[1]))]


def only_jobs(systems: list[dict]) -> list[dict]:
    """What someone with Automation, not an admin, sees of with_systems(): the Ansible servers and their jobs, nothing else about the network."""
    found = []
    for system in systems:
        it = system["integration"]
        if it and "jobs" in it:
            offered = {value for job in it["jobs"] for given in job["inputs"] for value in given["values"]}
            found.append({**{key: system[key] for key in ("system", "address", "state", "reported_at")}, "checks": [], "findings": [],
                          "integration": {**{key: it[key] for key in ("id", "tool", "name", "jobs", "asked_at", "requests")},
                                          "guests": {vmid: name for vmid, name in it["guests"].items() if vmid in offered}}})
    return found
