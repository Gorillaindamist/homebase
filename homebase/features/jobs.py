"""Jobs an admin, or someone with the Automation role, asks a connected Ansible server to run (tools/ansible_jobs.py there).

Homebase never reaches the server. Its checker asks every few minutes, sending the jobs
its own allowed jobs file lists (the catalog: each job's inputs and the only values they
may take), and takes one waiting request at a time. It checks the request against that
file again, so Homebase can only ask for what the server already allows. For now every
job runs as a preview (--check); the checker adds that flag itself.

The playbook's result arrives like any other run (playbooks.py), carrying the request's
id: then the run's hosts and the messages of its debug tasks are kept with the request,
so the preview can be read here. Then the checker reports the exit code.
"""

import json
import re
import sqlite3

from homebase import database
from datetime import datetime, timedelta, timezone

from homebase.common.clock import iso, utcnow_iso
from homebase.common.errors import ConflictError, ValidationError

JOBS_MAX = 20
INPUTS_MAX = 5
VALUES_MAX = 500
LABEL_MAX_LENGTH = 100
VALUE_MAX_LENGTH = 100
MESSAGES_MAX = 20
MESSAGE_MAX_LENGTH = 4000
STUCK = timedelta(hours=1)  # a running request older than this failed: the checker stops a job after 30 minutes
REQUESTS_KEPT = 50          # per server, the newest; waiting and running ones are always kept
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,49}$")
STATUSES = ("waiting", "running", "done", "failed", "cancelled")


def _text(value, what: str, longest: int) -> str:
    if not isinstance(value, (str, int)) or isinstance(value, bool) or not str(value).strip():
        raise ValidationError(f"{what} must be text.")
    return " ".join(str(value).split())[:longest]


def _key(value, what: str) -> str:
    if not isinstance(value, str) or not _NAME.match(value):
        raise ValidationError(f"{what} must be lower-case letters, digits, - or _.")
    return value


def validate_catalog(sent) -> list[dict]:
    """[{"name", "label", "inputs": [{"name", "label", "values": [...]}]}], from the checker."""
    if not isinstance(sent, list) or len(sent) > JOBS_MAX or not all(isinstance(job, dict) for job in sent):
        raise ValidationError(f"jobs must list at most {JOBS_MAX} jobs.")
    catalog, names = [], set()
    for job in sent:
        inputs = job.get("inputs")
        if not isinstance(inputs, list) or len(inputs) > INPUTS_MAX or not all(isinstance(i, dict) for i in inputs):
            raise ValidationError(f"each job has at most {INPUTS_MAX} inputs.")
        clean = {"name": _key(job.get("name"), "a job's name"), "label": _text(job.get("label"), "a job's label", LABEL_MAX_LENGTH),
                 "inputs": []}
        for given in inputs:
            values = given.get("values")
            if not isinstance(values, list) or not 1 <= len(values) <= VALUES_MAX:
                raise ValidationError(f"each input needs 1 to {VALUES_MAX} values.")
            clean["inputs"].append({"name": _key(given.get("name"), "an input's name"),
                                    "label": _text(given.get("label"), "an input's label", LABEL_MAX_LENGTH),
                                    "values": [_text(v, "a value", VALUE_MAX_LENGTH) for v in values]})
        if clean["name"] in names or len({i["name"] for i in clean["inputs"]}) < len(clean["inputs"]):
            raise ValidationError("job and input names must be unique.")
        names.add(clean["name"])
        catalog.append(clean)
    return catalog


def _row(row) -> dict:
    return {"id": row["id"], "job": row["job"], "label": row["label"], "inputs": json.loads(row["inputs"]),
            "status": row["status"], "asked_by": row["asked_by_name"], "asked_at": row["asked_at"],
            "taken_at": row["taken_at"], "finished_at": row["finished_at"], "exit_code": row["exit_code"],
            "hosts": json.loads(row["hosts"]), "messages": json.loads(row["messages"])}


def recent(conn: sqlite3.Connection, integration_id: int) -> list[dict]:
    return [_row(row) for row in conn.execute(
        "SELECT r.*, COALESCE(NULLIF(u.name, ''), u.username) AS asked_by_name FROM integration_requests r "
        "JOIN users u ON u.id = r.asked_by WHERE r.integration_id = ? ORDER BY r.id DESC", (integration_id,))]


def ask(conn: sqlite3.Connection, row: dict, user_id: int, data: dict) -> dict:
    """{"job", "inputs": {name: value}}: only a job and values the server's own catalog lists."""
    catalog = {job["name"]: job for job in json.loads(row["jobs"])}
    job = catalog.get(data.get("job"))
    if job is None:
        raise ValidationError("The Ansible server doesn't offer that job.")
    given = data.get("inputs")
    if not isinstance(given, dict) or set(given) != {i["name"] for i in job["inputs"]}:
        raise ValidationError("Give every input of the job, and nothing else.")
    for item in job["inputs"]:
        if not isinstance(given[item["name"]], str) or given[item["name"]] not in item["values"]:
            raise ValidationError(f"{item['label']} must be one of the values the Ansible server allows.")
    with database.transaction(conn):
        cursor = conn.execute(
            "INSERT INTO integration_requests (integration_id, job, label, inputs, asked_by, asked_at) VALUES (?, ?, ?, ?, ?, ?)",
            (row["id"], job["name"], job["label"], json.dumps(given), user_id, utcnow_iso()))
        _forget_old(conn, row["id"])
    return {"id": cursor.lastrowid, "label": job["label"], "inputs": given}


def cancel(conn: sqlite3.Connection, row: dict, request_id: int) -> dict:
    """Only while it waits: once the server took it, Homebase can't stop it."""
    with database.transaction(conn):
        found = conn.execute("SELECT * FROM integration_requests WHERE id = ? AND integration_id = ?", (request_id, row["id"])).fetchone()
        if found is None:
            raise LookupError
        if found["status"] != "waiting":
            raise ConflictError("The Ansible server has already taken it.")
        conn.execute("UPDATE integration_requests SET status = 'cancelled', finished_at = ? WHERE id = ?", (utcnow_iso(), request_id))
    return dict(found)


def take(conn: sqlite3.Connection, row: dict, data: dict) -> dict | None:
    """The checker's visit: keep its catalog, hand it the oldest waiting request (now running)."""
    catalog = validate_catalog(data.get("jobs"))
    with database.transaction(conn):   # IMMEDIATE: two checkers at once can't take the same request
        conn.execute("UPDATE integrations SET jobs = ?, asked_at = ? WHERE id = ?", (json.dumps(catalog), utcnow_iso(), row["id"]))
        conn.execute("UPDATE integration_requests SET status = 'failed', exit_code = -1, finished_at = ? "
                     "WHERE integration_id = ? AND status = 'running' AND taken_at < ?",
                     (utcnow_iso(), row["id"], iso(datetime.now(timezone.utc) - STUCK)))
        found = conn.execute("SELECT * FROM integration_requests WHERE integration_id = ? AND status = 'waiting' ORDER BY id LIMIT 1",
                             (row["id"],)).fetchone()
        if found is None:
            return None
        conn.execute("UPDATE integration_requests SET status = 'running', taken_at = ? WHERE id = ?", (utcnow_iso(), found["id"]))
    return {"id": found["id"], "job": found["job"], "inputs": json.loads(found["inputs"])}


def finish(conn: sqlite3.Connection, row: dict, request_id: int, data: dict) -> dict:
    """{"exit_code"}: ansible-playbook's, or -1 if it didn't start or ran too long."""
    code = data.get("exit_code")
    if isinstance(code, bool) or not isinstance(code, int) or not -1 <= code <= 255:
        raise ValidationError("exit_code must be a whole number from -1 to 255.")
    with database.transaction(conn):
        found = conn.execute("SELECT * FROM integration_requests WHERE id = ? AND integration_id = ? AND status = 'running'",
                             (request_id, row["id"])).fetchone()
        if found is None:
            raise LookupError
        conn.execute("UPDATE integration_requests SET status = ?, exit_code = ?, finished_at = ? WHERE id = ?",
                     ("done" if code == 0 else "failed", code, utcnow_iso(), request_id))
    return dict(found)


def validate_messages(sent) -> list[dict]:
    if not isinstance(sent, list) or len(sent) > MESSAGES_MAX or not all(isinstance(m, dict) for m in sent):
        raise ValidationError(f"messages must list at most {MESSAGES_MAX} messages.")
    if not all(isinstance(m.get("message"), str) for m in sent):
        raise ValidationError("each message must be text.")
    return [{"task": _text(m.get("task"), "a message's task", LABEL_MAX_LENGTH), "message": m["message"][:MESSAGE_MAX_LENGTH]}
            for m in sent]


def attach_run(conn: sqlite3.Connection, integration_id: int, request_id: int, run: dict, messages: list[dict]) -> None:
    """The run a request started: its hosts and messages go with the request. Any other id is ignored."""
    conn.execute("UPDATE integration_requests SET hosts = ?, messages = ? WHERE id = ? AND integration_id = ? AND status = 'running'",
                 (json.dumps(run["hosts"]), json.dumps(messages), request_id, integration_id))


def _forget_old(conn: sqlite3.Connection, integration_id: int) -> None:
    conn.execute("DELETE FROM integration_requests WHERE integration_id = ? AND status NOT IN ('waiting', 'running') AND id NOT IN "
                 "(SELECT id FROM integration_requests WHERE integration_id = ? ORDER BY id DESC LIMIT ?)",
                 (integration_id, integration_id, REQUESTS_KEPT))
