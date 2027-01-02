"""Card API endpoints (mounted at /api by app.py)."""

import logging

from flask import Blueprint, abort, g, jsonify

from homebase import config, database
from homebase.common.errors import ValidationError
from homebase.common.requests import json_object
from homebase.features import activity, outdoor, workflow
from homebase.features import cards as card_repo
from homebase.features import comments as comment_repo
from homebase.features.auth import admin_required
from homebase.routes.archive import run_auto_archive

logger = logging.getLogger("homebase")

bp = Blueprint("cards", __name__)


def _watch_detail(before: dict, after: dict) -> str:
    """What watchers hear about: "moved:Done;assigned:alice;due:2026-12-20", or "".

    An empty value means unassigned or no due date. A new card has nothing to report.
    """
    if not before:
        return ""
    parts = []
    if before.get("status") != after.get("status"):
        parts.append("moved:" + workflow.label_for(after["status"]))
    if before.get("owner_id") != after.get("owner_id"):
        parts.append("assigned:" + (after.get("owner_name") or ""))
    if before.get("due_date") != after.get("due_date"):
        parts.append("due:" + (after.get("due_date") or ""))
    return ";".join(parts)


def _notify_changes(before: dict, after: dict) -> None:
    """Bell notifications for a card change (never to the person making it).

    The change is already saved; a failed notification is logged, not raised.
    """
    actor = g.user["id"]
    try:
        told = set()
        if after.get("owner_id") is not None and after.get("owner_id") != before.get("owner_id"):
            if comment_repo.notify(g.conn, after["owner_id"], actor, "assigned", after["id"]):
                told.add(after["owner_id"])
        elif before and before.get("status") != after.get("status"):
            if comment_repo.notify(g.conn, after.get("owner_id"), actor, "moved", after["id"],
                                   detail=workflow.label_for(after["status"])):
                told.add(after["owner_id"])
        detail = _watch_detail(before, after)
        if detail:
            comment_repo.notify_watchers(g.conn, after["id"], actor, detail, skip=told)
    except Exception:
        g.conn.rollback()
        logger.exception("Could not record notification for card %s", after.get("id"))


@bp.get("/workflow")
def get_workflow():
    """Workflow columns in display order; the frontend renders from this."""
    return jsonify(workflow.api_representation())


@bp.get("/cards")
def list_cards():
    """Cards on the board (archived and trashed cards are left out)."""
    run_auto_archive()
    return jsonify(outdoor.flag(g.conn, card_repo.list_cards(g.conn), config.CHECKS_DIR))


@bp.post("/cards")
def create_card():
    return jsonify(create_from(json_object())), 201


def create_from(data: dict, **logged) -> dict:
    """Create a card from API fields, notify and log it. `logged` goes in the Activity entry."""
    card = card_repo.create_card(
        g.conn,
        title=data.get("title"),
        description=data.get("description", ""),
        # The chosen column; omitted or empty means the first column.
        status=data.get("status") or workflow.DEFAULT_STATUS,
        priority=data.get("priority"),
        category=data.get("category"),
        start_date=data.get("start_date"),
        due_date=data.get("due_date"),
        created_by=g.user["id"],
        # Default owner to the creator; an explicit "owner" (id or null) overrides.
        owner=g.user["id"] if "owner" not in data else data.get("owner"),
        epic=data.get("epic"),
    )
    logger.info("Card created: id=%s title=%r", card["id"], card["title"])
    _notify_changes({}, card)
    activity.record("card.create", card_id=card["id"], title=card["title"], **logged,
                    changes=activity.card_changes({}, card))
    return card


@bp.get("/cards/<int:card_id>")
def get_card(card_id: int):
    card = card_repo.get_card(g.conn, card_id)
    if card is None:
        abort(404, description="Task not found.")
    return jsonify(outdoor.flag(g.conn, [card], config.CHECKS_DIR)[0])


@bp.put("/cards/<int:card_id>")
def update_card(card_id: int):
    data = json_object()
    before = card_repo.get_card(g.conn, card_id)
    card = card_repo.update_card(g.conn, card_id, data, g.user["id"])
    if card is None:
        abort(404, description="Task not found.")
    logger.info("Card updated: id=%s", card_id)
    changes = activity.card_changes(before or {}, card)
    if changes:
        activity.record("card.update", card_id=card_id, title=card["title"], changes=changes)
        _notify_changes(before or {}, card)
    return jsonify(card)


@bp.patch("/cards/<int:card_id>")
def move_card(card_id: int):
    """Move/reorder a card (drag-and-drop): body is {status?, position?}."""
    data = json_object()
    if not data:
        raise ValidationError("Request body must include status and/or position.")
    before = card_repo.get_card(g.conn, card_id)
    card = card_repo.move_card(g.conn, card_id, data.get("status"), data.get("position", 0), g.user["id"])
    if card is None:
        abort(404, description="Task not found.")
    logger.info(
        "Card moved: id=%s status=%s position=%s", card_id, card["status"], card["position"]
    )
    changes = activity.card_changes(before or {}, card)
    if changes:
        activity.record("card.move", card_id=card_id, title=card["title"], changes=changes)
        _notify_changes(before or {}, card)
    return jsonify(card)


@bp.delete("/cards/<int:card_id>")
def delete_card(card_id: int):
    """Move a card to the trash: admins any card, everyone else only cards they created."""
    before = card_repo.get_card(g.conn, card_id)
    if before is None:
        abort(404, description="Task not found.")
    if g.user["role"] != "admin" and before.get("created_by") != g.user["id"]:
        abort(403, description="You can only delete tasks you created.")
    if not card_repo.trash_card(g.conn, card_id, g.user["id"]):
        abort(404, description="Task not found.")
    logger.info("Card moved to trash: id=%s", card_id)
    # Keep the whole card so it can be recreated from the log too.
    activity.record("card.delete", card_id=card_id, title=before["title"], card=before)
    return "", 204


# ---------------------------------------------------------------------------
# Trash (admins): deleted cards wait here until restored or deleted for good.
# ---------------------------------------------------------------------------

@bp.get("/trash")
@admin_required
def list_trash():
    return jsonify(card_repo.list_trash(g.conn))


@bp.post("/trash/<int:card_id>/restore")
@admin_required
def restore_card(card_id: int):
    before = card_repo.get_card(g.conn, card_id, include_deleted=True)
    card = card_repo.restore_card(g.conn, card_id)
    if card is None:
        abort(404, description="That task isn't in the trash.")
    logger.info("Card restored from trash: id=%s", card_id)
    activity.record("card.restore", card_id=card_id, title=card["title"],
                    **activity.epic_returned(before, card))
    return jsonify(card)


def _purge(card_id: int) -> bool:
    """False if the card isn't in the trash."""
    # This is the one change that can't be undone in the app, so the log keeps
    # the card and every comment on it: written first, and no entry, no delete.
    with database.transaction(g.conn):
        card = card_repo.get_card(g.conn, card_id, include_deleted=True)
        if card is None or card["deleted_at"] is None:
            return False
        if not activity.record("card.purge", card_id=card_id, title=card["title"], card=card,
                               comments=comment_repo.list_comments(g.conn, card_id)):
            abort(500, description="Not deleted: Homebase couldn't save a copy to the activity log. "
                                   "Check the server's disk space.")
        return card_repo.purge_card(g.conn, card_id)


@bp.delete("/trash/<int:card_id>")
@admin_required
def purge_card(card_id: int):
    """Delete a trashed card for good."""
    if not _purge(card_id):
        abort(404, description="That task isn't in the trash.")
    return "", 204


@bp.delete("/trash")
@admin_required
def empty_trash():
    """Delete every trashed card for good."""
    return jsonify(purged=sum(_purge(card["id"]) for card in card_repo.list_trash(g.conn)))


# ---------------------------------------------------------------------------
# Revert (admins): undo one logged edit, from the Activity Log.
# ---------------------------------------------------------------------------

# Logged field -> card API field. Derived fields (owner_name, epic_title,
# position...) follow automatically and are never reverted directly.
_REVERTIBLE = {
    "title": "title", "description": "description", "priority": "priority",
    "category": "category", "start_date": "start_date", "due_date": "due_date",
    "owner_id": "owner", "epic_id": "epic", "status": "status",
}


@bp.post("/cards/<int:card_id>/revert")
@admin_required
def revert_card(card_id: int):
    """Put back the old values from one activity-log entry.

    Body: {"changes": {field: [old, new], ...}} (the entry's `changes`). A
    field is reverted only if it still has the logged new value; fields
    changed again since are skipped and listed, so a later edit is never
    silently overwritten.
    """
    data = json_object()
    changes = data.get("changes")
    if not isinstance(changes, dict) or not changes:
        raise ValidationError("changes must be the activity entry's {field: [old, new]} object.")
    card = card_repo.get_card(g.conn, card_id)
    if card is None:
        abort(404, description="Task not found (it may be in the trash; restore it first).")
    payload, reverted, skipped = {}, [], []
    for field, pair in changes.items():
        if field not in _REVERTIBLE:
            continue
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValidationError(f"changes.{field} must be [old, new].")
        old_value, new_value = pair
        if card.get(field) == new_value:
            payload[_REVERTIBLE[field]] = old_value
            reverted.append(field)
        else:
            skipped.append(field)
    if not payload:
        return jsonify(error="Nothing to revert: those fields have changed again since.",
                       skipped=skipped), 409
    after = card_repo.update_card(g.conn, card_id, payload, g.user["id"])
    if after is None:
        abort(404, description="Task not found.")
    activity.record("card.revert", card_id=card_id, title=after["title"],
                    changes=activity.card_changes(card, after), skipped=skipped)
    _notify_changes(card, after)
    return jsonify(card=after, reverted=reverted, skipped=skipped)
