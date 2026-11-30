"""Card API endpoints (mounted at /api by app.py)."""

import logging

from flask import Blueprint, abort, g, jsonify, request

import activity
import cards as card_repo
import workflow
from cards import CardValidationError
from auth import admin_required

logger = logging.getLogger("kanban")

bp = Blueprint("cards", __name__)


def _json_object() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise CardValidationError("Request body must be a JSON object.")
    return data


@bp.get("/workflow")
def get_workflow():
    """Workflow columns in display order; the frontend renders from this."""
    return jsonify(workflow.api_representation())


@bp.get("/cards")
def list_cards():
    return jsonify(card_repo.list_cards(g.conn))


@bp.post("/cards")
def create_card():
    data = _json_object()
    card = card_repo.create_card(
        g.conn,
        title=data.get("title"),
        description=data.get("description", ""),
        priority=data.get("priority"),
        category=data.get("category"),
        start_date=data.get("start_date"),
        due_date=data.get("due_date"),
        created_by=g.user["id"],
        # Default owner to the creator; an explicit "owner" (id or null) overrides.
        owner=g.user["id"] if "owner" not in data else data.get("owner"),
    )
    logger.info("Card created: id=%s title=%r", card["id"], card["title"])
    activity.record("card.create", card_id=card["id"], title=card["title"],
                    changes=activity.card_changes({}, card))
    return jsonify(card), 201


@bp.get("/cards/<int:card_id>")
def get_card(card_id: int):
    card = card_repo.get_card(g.conn, card_id)
    if card is None:
        abort(404, description="Card not found.")
    return jsonify(card)


@bp.put("/cards/<int:card_id>")
def update_card(card_id: int):
    data = _json_object()
    before = card_repo.get_card(g.conn, card_id)
    card = card_repo.update_card(g.conn, card_id, data)
    if card is None:
        abort(404, description="Card not found.")
    logger.info("Card updated: id=%s", card_id)
    changes = activity.card_changes(before or {}, card)
    if changes:
        activity.record("card.update", card_id=card_id, title=card["title"], changes=changes)
    return jsonify(card)


@bp.patch("/cards/<int:card_id>")
def move_card(card_id: int):
    """Move/reorder a card (drag-and-drop): body is {status?, position?}."""
    data = _json_object()
    if not data:
        raise CardValidationError("Request body must include status and/or position.")
    before = card_repo.get_card(g.conn, card_id)
    card = card_repo.move_card(g.conn, card_id, data.get("status"), data.get("position", 0))
    if card is None:
        abort(404, description="Card not found.")
    logger.info(
        "Card moved: id=%s status=%s position=%s", card_id, card["status"], card["position"]
    )
    changes = activity.card_changes(before or {}, card)
    if changes:
        activity.record("card.move", card_id=card_id, title=card["title"], changes=changes)
    return jsonify(card)


@bp.delete("/cards/<int:card_id>")
@admin_required
def delete_card(card_id: int):
    before = card_repo.get_card(g.conn, card_id)
    if not card_repo.delete_card(g.conn, card_id):
        abort(404, description="Card not found.")
    logger.info("Card deleted: id=%s", card_id)
    # Keep the whole card so it can be recreated from the log.
    activity.record("card.delete", card_id=card_id,
                    title=before["title"] if before else None, card=before)
    return "", 204
