"""Automation endpoints (mounted at /api by app.py): scanners report findings,
people review them in the Automation tab. See automation.py for the rules."""

from flask import Blueprint, abort, g, jsonify, request

from homebase.features import activity, automation, workflow
from homebase.features import cards as card_repo
from homebase.features.cards import CardValidationError

bp = Blueprint("automation", __name__)


def _json_object() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise CardValidationError("Request body must be a JSON object.")
    return data


def _finding_or_404(card_id: int) -> dict:
    finding = automation.get_finding(g.conn, card_id)
    if finding is None or card_repo.get_card(g.conn, card_id) is None:
        abort(404, description="No automated finding is linked to that card.")
    return finding


@bp.post("/automation/report")
def report():
    """One scan's findings for one source; see automation.py for the body and rules."""
    report = automation.validate_report(g.conn, _json_object())
    result = automation.apply_report(g.conn, report, g.user["id"])
    for card_id in result["created"]:
        card = card_repo.get_card(g.conn, card_id)
        activity.record("card.create", card_id=card_id, title=card["title"],
                        changes=activity.card_changes({}, card))
    activity.record("automation.report", source=report["source"],
                    findings=len(report["findings"]),
                    **{key: ids for key, ids in result.items() if ids and key != "unchanged"})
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
        raise CardValidationError("dismissed must be true or false.")
    automation.set_dismissed(g.conn, card_id, g.user["id"], dismissed)
    if dismissed:
        card_repo.update_card(g.conn, card_id, {"status": workflow.ordered_statuses()[-1]})
    card = card_repo.get_card(g.conn, card_id)
    activity.record("automation.dismiss" if dismissed else "automation.undismiss",
                    card_id=card_id, title=card["title"])
    return jsonify(card)
