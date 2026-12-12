"""Integrations and the Systems page (mounted at /api by app.py). Administrators only.

No response ever holds a tool's key: see features/integrations.py."""

from flask import Blueprint, abort, g, jsonify

from homebase.common.requests import json_object
from homebase.features import activity, automation, integrations
from homebase.features.auth import admin_required
from homebase.tools import TOOLS

bp = Blueprint("integrations", __name__)


def _or_404(integration_id: int) -> dict:
    return integrations.get(g.conn, integration_id) or abort(404, description="Integration not found.")


def _name(row: dict) -> str:
    return f"{TOOLS[row['tool']].NAME} {row['address']}"


@bp.get("/systems")
@admin_required
def systems():
    """The watched tools and their health. Admins only: facts describe the network."""
    return jsonify(integrations.with_systems(g.conn, automation.list_systems(g.conn)))


@bp.get("/integrations/tools")
@admin_required
def tools():
    """What can be connected, and whether the checks container runs."""
    return jsonify(running=integrations.running(), tools=[
        {"key": key, "name": tool.NAME, "will": tool.WILL, "wont": tool.WONT,
         "secret": tool.SECRET, "secret_help": tool.SECRET_HELP} for key, tool in TOOLS.items()])


@bp.post("/integrations")
@admin_required
def create():
    """{"tool", "address", "secret", "every", "owner"}"""
    row = integrations.create(g.conn, json_object())
    activity.record("integration.create", name=_name(row))
    return jsonify(id=row["id"]), 201


@bp.patch("/integrations/<int:integration_id>")
@admin_required
def update(integration_id: int):
    """Any of {"secret", "every", "owner", "paused"}."""
    row, data = _or_404(integration_id), json_object()
    new = integrations.update(g.conn, row, data)
    changes = {field: [row[field], new[field]] for field in ("every", "owner_id", "paused") if row[field] != new[field]}
    if "secret" in data:
        changes["key"] = ["", "replaced"]
    if changes:
        activity.record("integration.update", name=_name(row), changes=changes)
    return jsonify(id=row["id"])


@bp.delete("/integrations/<int:integration_id>")
@admin_required
def delete(integration_id: int):
    row = _or_404(integration_id)
    integrations.remove(g.conn, row)
    activity.record("integration.delete", name=_name(row))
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
