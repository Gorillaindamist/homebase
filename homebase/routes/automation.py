"""Automation endpoints (mounted at /api by app.py): scanners report findings,
people review them in the Automation tab. See automation.py for the rules."""

from flask import Blueprint, abort, g, jsonify, request

from homebase.common.errors import ValidationError
from homebase.common.requests import json_object
from homebase.features import activity, automation, workflow
from homebase.features import cards as card_repo
from homebase.features.auth import admin_required

bp = Blueprint("automation", __name__)

# A full report (FINDINGS_MAX findings with long descriptions) is far over the
# app's 64 KB request limit, so this one endpoint gets more room.
REPORT_MAX_BYTES = 1_200_000


def _finding_or_404(card_id: int) -> dict:
    finding = automation.get_finding(g.conn, card_id)
    if finding is None or card_repo.get_card(g.conn, card_id) is None:
        abort(404, description="No automated finding is linked to that card.")
    return finding


@bp.post("/automation/report")
def report():
    """One scan's findings for one source; see automation.py for the body and rules."""
    request.max_content_length = REPORT_MAX_BYTES
    report = automation.validate_report(g.conn, json_object())
    result = automation.apply_report(g.conn, report, g.user["id"])
    for card_id in result["created"]:
        card = card_repo.get_card(g.conn, card_id)
        activity.record("card.create", card_id=card_id, title=card["title"],
                        changes=activity.card_changes({}, card))
    changed = {key: ids for key, ids in result.items() if ids and key not in ("unchanged", "suppressed")}
    # A scanner that reports every few minutes would fill the log with "nothing new".
    if changed or not (report["expect_within"] or report["system"]):
        if result["suppressed"]:
            changed["suppressed"] = result["suppressed"]
        activity.record("automation.report", source=report["source"],
                        findings=len(report["findings"]), **changed)
    return jsonify(source=report["source"], **result)


@bp.get("/systems")
@admin_required
def systems():
    """The watched tools and their health. Admins only: facts describe the network."""
    return jsonify(automation.list_systems(g.conn))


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
    automation.set_dismissed(g.conn, card_id, g.user["id"], dismissed)
    if dismissed:
        card_repo.update_card(g.conn, card_id, {"status": workflow.done_status()}, g.user["id"])
    card = card_repo.get_card(g.conn, card_id)
    activity.record("automation.dismiss" if dismissed else "automation.undismiss",
                    card_id=card_id, title=card["title"])
    return jsonify(card)
