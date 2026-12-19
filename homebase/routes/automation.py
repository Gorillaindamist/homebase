"""Automation endpoints (mounted at /api by app.py): scanners report findings,
people review them in the Automation tab. See automation.py for the rules."""

from flask import Blueprint, abort, g, jsonify, request

from homebase.common.errors import ValidationError
from homebase.common.requests import json_object
from homebase.features import activity, automation, integrations, workflow
from homebase.features import cards as card_repo

bp = Blueprint("automation", __name__)

# A full report (FINDINGS_MAX findings with long descriptions) is far over the
# app's 64 KB request limit, so this one endpoint gets more room.
REPORT_MAX_BYTES = 1_200_000


def _finding_or_404(card_id: int) -> dict:
    finding = automation.get_finding(g.conn, card_id)
    if finding is None or card_repo.get_card(g.conn, card_id) is None:
        abort(404, description="No automated finding is linked to that task.")
    return finding


@bp.post("/automation/report")
def report():
    """One scan's findings for one source; see automation.py for the body and rules."""
    request.max_content_length = REPORT_MAX_BYTES
    report = automation.validate_report(g.conn, json_object())
    result = automation.apply_report(g.conn, report, g.user["id"])
    automation.log_report(g.conn, report, result)
    return jsonify(source=report["source"], **result)


@bp.post("/automation/cards/<int:card_id>/review")
def review(card_id: int):
    """Accept a finding onto the board (it leaves the Automation inbox)."""
    _finding_or_404(card_id)
    automation.mark_reviewed(g.conn, card_id, g.user["id"])
    card = card_repo.get_card(g.conn, card_id)
    activity.record("automation.review", card_id=card_id, title=card["title"])
    return jsonify(card)


@bp.post("/automation/cards/<int:card_id>/dismiss")
def dismiss(card_id: int):
    """Won't fix / false positive: move the card to Done and stop later scans
    from reopening it. {"dismissed": false} lifts the suppression again."""
    _finding_or_404(card_id)
    data = request.get_json(silent=True) or {}
    dismissed = data.get("dismissed", True) if isinstance(data, dict) else True
    if not isinstance(dismissed, bool):
        raise ValidationError("dismissed must be true or false.")
    # Dismissing stops later runs from reopening it, so an AI or a lost key could switch monitoring off.
    if dismissed and integrations.reported(g.conn, card_id) and (
            g.user["role"] != "admin" or "api_key_id" in g.user.keys()):
        abort(403, description="Only an administrator, signed in with a password, can dismiss an alert from a connected tool.")
    automation.set_dismissed(g.conn, card_id, g.user["id"], dismissed)
    if dismissed:
        card_repo.update_card(g.conn, card_id, {"status": workflow.done_status()}, g.user["id"])
    card = card_repo.get_card(g.conn, card_id)
    activity.record("automation.dismiss" if dismissed else "automation.undismiss",
                    card_id=card_id, title=card["title"])
    return jsonify(card)
