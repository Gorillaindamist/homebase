"""Integrations and the Systems page (mounted at /api by app.py). Administrators only,
except the Ansible server's jobs, which people with Automation may use too.

No response ever holds a tool's key: see features/integrations.py."""

import json
import sqlite3
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, g, jsonify, request

from homebase.common.requests import json_object
from homebase.features import activity, automation, integrations, jobs
from homebase.common.errors import ConflictError, ValidationError
from homebase.features.auth import admin_required, automation_required
from homebase.tools import TOOLS

bp = Blueprint("integrations", __name__)
RUN_MAX_BYTES = 1024 * 1024   # 500 hosts with their pending updates


def _or_404(integration_id: int) -> dict:
    return integrations.get(g.conn, integration_id) or abort(404, description="Integration not found.")


def _name(row: dict) -> str:
    return f"{integrations.label(row)} {row['address']}"


@bp.get("/systems")
@automation_required
def systems():
    """The watched tools and their health. Facts describe the network, so Automation alone gets only the jobs."""
    found = integrations.with_systems(g.conn, automation.list_systems(g.conn))
    return jsonify(found if g.user["role"] == "admin" else integrations.only_jobs(found))


@bp.delete("/systems")
@admin_required
def forget_system():
    """?system=&address=: one a script of your own reports. DELETE /integrations/<id> is for connected ones."""
    system, address = request.args.get("system", ""), request.args.get("address", "")
    if not automation.forget_system(g.conn, system, address):
        abort(404, description="System not found.")
    activity.record("integration.delete", name=f"{system} {address}".strip())
    return "", 204


@bp.get("/integrations/tools")
@admin_required
def tools():
    """What can be connected, and whether the checks container runs."""
    return jsonify(running=integrations.running(), tools=[
        {"key": key, "name": tool.NAME, "about": getattr(tool, "ABOUT", ""), "will": tool.WILL, "wont": tool.WONT,
         "secret": tool.SECRET, "secret_help": tool.SECRET_HELP, "sets_up": bool(tool.RUNS or tool.REPORTS), "reports": bool(tool.REPORTS), "address": tool.ADDRESS} for key, tool in TOOLS.items()])


@bp.post("/integrations")
@admin_required
def create():
    """{"tool", "address", "name", "secret", "every", "owner"}"""
    row = integrations.create(g.conn, json_object())
    activity.record("integration.create", name=_name(row))
    return jsonify(id=row["id"]), 201


@bp.patch("/integrations/<int:integration_id>")
@admin_required
def update(integration_id: int):
    """Any of {"name", "secret", "every", "owner", "paused"}."""
    row, data = _or_404(integration_id), json_object()
    new, applied = integrations.update(g.conn, row, data)
    changes = {field: [row[field], new[field]] for field in ("name", "every", "owner_id", "paused") if row[field] != new[field]}
    if "secret" in data:
        changes["key"] = ["", "replaced"]
    if changes:
        activity.record("integration.update", name=_name(row), changes=changes)
    if applied:
        automation.log_report(g.conn, *applied)
    return jsonify(id=row["id"])


@bp.delete("/integrations/<int:integration_id>")
@admin_required
def delete(integration_id: int):
    row = _or_404(integration_id)
    integrations.remove(g.conn, row)
    activity.record("integration.delete", name=_name(row))
    return "", 204


@bp.post("/integrations/<int:integration_id>/watch")
@admin_required
def watch(integration_id: int):
    """{"hosts": [...]}: check these servers of the Ansible server's inventory too, at the address they have there."""
    row = _or_404(integration_id)
    if not TOOLS[row["tool"]].RUNS:
        raise ValidationError("Only an Ansible server knows other servers.")
    made = integrations.watch(g.conn, row, json_object().get("hosts"), g.user["id"])
    for new in made:
        activity.record("integration.create", name=_name(new))
    return jsonify(ids=[new["id"] for new in made]), 201


def _follow(row: dict) -> None:
    """Servers watched for this Ansible server may have moved. No problem here may cost it its answer: a job it
    just took would be lost."""
    try:
        for name, was, now in integrations.follow(g.conn, row):
            activity.record("integration.update", name=f"{name} {now}", changes={"address": [was, now]})
    except (ConflictError, ValidationError, sqlite3.Error) as problem:   # no checks container, say; its next message tries again
        current_app.logger.warning("Couldn't follow the servers of %s: %s", _name(row), problem)


@bp.post("/integrations/<int:integration_id>/key")
@admin_required
def new_key(integration_id: int):
    """The script that makes the tool send its results, with a new key in it. The one
    before stops working. HOMEBASE_URL in it stands for the address the tool should use.
    For Ansible, {"jobs": {...}} also sets up jobs (tools/ansible.py, validate_jobs)."""
    row, sent = _or_404(integration_id), request.get_json(silent=True) or {}
    tool, answers = TOOLS[row["tool"]], None
    if isinstance(sent, dict) and sent.get("jobs") is not None:   # before the old key stops working
        if not tool.RUNS:
            raise ValidationError("Only an Ansible server runs jobs.")
        answers = tool.validate_jobs(sent["jobs"])
    token = integrations.new_key(g.conn, row)
    activity.record("integration.update", name=_name(row), changes={"key": ["", "replaced"]})
    script = tool.setup({**_settings(token), "name": row["address"]})
    return jsonify(setup=script + (tool.setup_jobs(answers) if answers else "")), 201


def _settings(token: str) -> dict:
    """What a script needs to reach this Homebase. The page puts its own address in for HOMEBASE_URL."""
    certificate = current_app.config["HTTPS_CERTIFICATE"]
    return {"url": "HOMEBASE_URL", "key": token, "ca": (certificate or {}).get("trust", "").splitlines()}


@bp.post("/integrations/<int:integration_id>/look")
@admin_required
def look(integration_id: int):
    """A command that has the Ansible server say, once, which projects, groups and playbooks it has."""
    row = _or_404(integration_id)
    token = integrations.look(g.conn, row)   # refuses any other tool
    script = TOOLS[row["tool"]].look(_settings(token))
    activity.record("integration.look", name=_name(row))
    return jsonify(script=script), 201


@bp.get("/integrations/<int:integration_id>/look")
@admin_required
def looked(integration_id: int):
    """{"waiting": true}, then {"projects": [...]}."""
    found = _or_404(integration_id)["found"]
    return jsonify(projects=json.loads(found)) if found else jsonify(waiting=True)


@bp.post("/integrations/found")
def found():
    """{"projects"}, from that command with its one-time key."""
    request.max_content_length = RUN_MAX_BYTES
    try:
        integrations.take_found(g.conn, g.user["api_key_id"] if "api_key_id" in g.user.keys() else 0, json_object())
    except LookupError:
        abort(403, description="This command works once, for 15 minutes. Make a new one in Homebase.")
    return "", 204


@bp.patch("/integrations/<int:integration_id>/playbooks")
@admin_required
def expect_run(integration_id: int):
    """{"playbook", "expected"}: how often it should run, "day", "week", "month", or "" for no matter."""
    row, data = _or_404(integration_id), json_object()
    before, applied = integrations.expect_run(g.conn, row, data)
    if before != data["expected"]:
        activity.record("integration.update", name=_name(row),
                        changes={f"{data['playbook']} should run every": [before, data["expected"]]})
    if applied:
        automation.log_report(g.conn, *applied)
    return jsonify(id=row["id"])


@bp.post("/integrations/runs")
def runs():
    """One playbook's result, from a connected tool with its own key; {} only tests the key."""
    request.max_content_length = RUN_MAX_BYTES
    row = integrations.of_key(g.conn, g.user["api_key_id"]) if "api_key_id" in g.user.keys() else None
    if row is None or not TOOLS[row["tool"]].RUNS:
        abort(403, description="Only a connected tool can send results, with the key Homebase made for it.")
    data = json_object()
    applied = integrations.take_run(g.conn, row, data) if data else None
    if applied:
        automation.log_report(g.conn, *applied)
    _follow(row)
    return jsonify(name=_name(row))


@bp.post("/integrations/report")
def report():
    """{"exit_code"}, from a script or scheduled job with its own key; {} only tests the key."""
    row = _of_key()
    if not TOOLS[row["tool"]].REPORTS:
        abort(403, description="Only a connected script can report, with the key Homebase made for it.")
    data = json_object()
    applied = integrations.take_report(g.conn, row, data) if data else None
    if applied:
        automation.log_report(g.conn, *applied)
    return jsonify(name=_name(row))


def _of_key() -> dict:
    row = integrations.of_key(g.conn, g.user["api_key_id"]) if "api_key_id" in g.user.keys() else None
    return row or abort(403, description="Only a connected tool can do this, with the key Homebase made for it.")


@bp.post("/integrations/requests/take")
def take_request():
    """The Ansible server's checker: {"jobs": its catalog, "hosts": its inventory's addresses}. Answers the oldest waiting request, or null."""
    row = _of_key()
    if not TOOLS[row["tool"]].RUNS:
        abort(403, description="Only an Ansible server runs jobs.")
    taken = jobs.take(g.conn, row, json_object())
    _follow(row)
    if taken:
        activity.record("integration.request.take", name=_name(row), request=taken["id"])
    return jsonify(request=taken)


@bp.post("/integrations/requests/<int:request_id>/progress")
def progress_request(request_id: int):
    """{"step"}, from the plugin, as each task named "step: ..." starts."""
    try:
        jobs.progress(g.conn, _of_key(), request_id, json_object())
    except LookupError:
        abort(404, description="No such running request for this server.")
    return jsonify(id=request_id)


@bp.post("/integrations/requests/<int:request_id>/finish")
def finish_request(request_id: int):
    """{"exit_code"}, from the checker, once the playbook has ended."""
    row = _of_key()
    try:
        done = jobs.finish(g.conn, row, request_id, data := json_object())
    except LookupError:
        abort(404, description="No such running request for this server.")
    if done["preview_id"] is not None:
        activity.record("integration.request.finish", name=_name(row), job=done["label"], request=request_id, exit_code=data["exit_code"])
    return jsonify(id=request_id)


@bp.post("/integrations/<int:integration_id>/requests")
@automation_required
def ask(integration_id: int):
    """{"job", "inputs"}: one of the jobs the Ansible server offers, as a preview."""
    row = _or_404(integration_id)
    if not TOOLS[row["tool"]].RUNS:
        raise ValidationError("Only an Ansible server runs jobs.")
    made = jobs.ask(g.conn, row, g.user["id"], json_object())
    activity.record("integration.request", name=_name(row), job=made["label"], inputs=made["inputs"])
    return jsonify(id=made["id"]), 201


@bp.post("/integrations/<int:integration_id>/requests/<int:request_id>/approve")
@automation_required
def approve(integration_id: int, request_id: int):
    """Run a preview for real, once: the same job and values, if the Ansible server allows it."""
    row = _or_404(integration_id)
    try:
        made = jobs.approve(g.conn, row, request_id, g.user["id"])
    except LookupError:
        abort(404, description="Request not found.")
    activity.record("integration.request.approve", name=_name(row), job=made["label"], inputs=made["inputs"], request=made["id"])
    return jsonify(id=made["id"]), 201


@bp.delete("/integrations/<int:integration_id>/requests/<int:request_id>")
@automation_required
def cancel(integration_id: int, request_id: int):
    """A request still waiting for the server."""
    row = _or_404(integration_id)
    try:
        found = jobs.cancel(g.conn, row, request_id)
    except LookupError:
        abort(404, description="Request not found.")
    activity.record("integration.request.cancel", name=_name(row), job=found["label"])
    return "", 204


@bp.post("/integrations/<int:integration_id>/batches")
@automation_required
def ask_batch(integration_id: int):
    """{"job", "inputs": [...]}: the same job for several servers, as previews."""
    row = _or_404(integration_id)
    if not TOOLS[row["tool"]].RUNS:
        raise ValidationError("Only an Ansible server runs jobs.")
    # Homebase's own server last: while it restarts, nobody can follow the others.
    own = integrations.hosts_at(g.conn, row, urlsplit("//" + request.host).hostname or "")
    made = jobs.ask_batch(g.conn, row, g.user["id"], json_object(), own)
    activity.record("integration.batch", name=_name(row), job=made["label"], inputs=made["inputs"], batch=made["batch"])
    return jsonify(batch=made["batch"]), 201


@bp.post("/integrations/<int:integration_id>/batches/<int:batch>/approve")
@automation_required
def approve_batch(integration_id: int, batch: int):
    """Run its previews for real, one after another, until one fails."""
    row = _or_404(integration_id)
    try:
        made = jobs.approve_batch(g.conn, row, batch, g.user["id"])
    except LookupError:
        abort(404, description="Batch not found.")
    activity.record("integration.batch.approve", name=_name(row), job=made["label"], inputs=made["inputs"], batch=made["batch"])
    return jsonify(batch=made["batch"]), 201


@bp.delete("/integrations/<int:integration_id>/batches/<int:batch>")
@automation_required
def cancel_batch(integration_id: int, batch: int):
    """Those of its requests the server hasn't taken yet."""
    row = _or_404(integration_id)
    try:
        found = jobs.cancel_batch(g.conn, row, batch)
    except LookupError:
        abort(404, description="Batch not found.")
    activity.record("integration.batch.cancel", name=_name(row), job=found["label"], inputs=found["inputs"], batch=batch)
    return "", 204


@bp.post("/integrations/test")
@admin_required
def start_test():
    """Try {"tool", "address", "secret"} once without saving it."""
    return jsonify(token=integrations.start_test(json_object())), 202


@bp.get("/integrations/test/<token>")
@admin_required
def test_result(token: str):
    """The answer, once; {"waiting": true} until there is one."""
    result = integrations.test_result(token)
    return jsonify(waiting=True) if result is None else jsonify(waiting=False, **result)
