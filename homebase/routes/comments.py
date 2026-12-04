"""Comment and notification API endpoints (mounted at /api by app.py)."""

import logging
import sqlite3

from flask import Blueprint, abort, current_app, g, jsonify, request

from homebase.common.errors import ValidationError
from homebase.common.requests import json_object
from homebase.features import activity
from homebase.features import cards as card_repo
from homebase.features import comments as comment_repo
from homebase.features import reminders as reminder_repo
from homebase.system import certificates

logger = logging.getLogger("homebase")

bp = Blueprint("comments", __name__)

NOTIFICATIONS_DEFAULT = 20
NOTIFICATIONS_MAX = 100


def _card_or_404(card_id: int) -> dict:
    card = card_repo.get_card(g.conn, card_id)
    if card is None:
        abort(404, description="Card not found.")
    return card


@bp.get("/cards/<int:card_id>/comments")
def list_comments(card_id: int):
    _card_or_404(card_id)
    return jsonify(comment_repo.list_comments(g.conn, card_id))


@bp.post("/cards/<int:card_id>/comments")
def add_comment(card_id: int):
    """Comment on a card ({"body": "..."}); @username mentions notify that user."""
    card = _card_or_404(card_id)
    data = json_object()
    comment, mentioned = comment_repo.create_comment(g.conn, card, g.user["id"], data.get("body"))
    activity.record("comment.create", card_id=card_id, title=card["title"],
                    comment_id=comment["id"], mentions=mentioned)
    return jsonify(comment), 201


@bp.delete("/comments/<int:comment_id>")
def delete_comment(comment_id: int):
    """Delete a comment: its author or an administrator."""
    comment = comment_repo.get_comment(g.conn, comment_id)
    if comment is None:
        abort(404, description="Comment not found.")
    if comment["user_id"] != g.user["id"] and g.user["role"] != "admin":
        abort(403, description="Only the comment's author or an administrator can delete it.")
    comment_repo.delete_comment(g.conn, comment_id)
    card = card_repo.get_card(g.conn, comment["card_id"])
    # Keep the text so a deleted comment can be recovered from the log.
    activity.record("comment.delete", card_id=comment["card_id"],
                    title=card["title"] if card else None, comment_id=comment_id,
                    author=comment["username"], body=comment["body"])
    return "", 204


def _remind_of_certificate_expiry() -> None:
    """Admins get a bell notification 30 and 7 days before, and once expired.

    Done when their bell asks for news, so it needs no background job. API keys
    never count as administrators, so AIs don't get it.
    """
    running = current_app.config["HTTPS_CERTIFICATE"]
    if running is None or g.user["role"] != "admin":
        return
    notice = certificates.expiry_notice(running)
    if notice is None:
        return
    # The fingerprint makes a renewed certificate start over.
    detail = " ".join([notice, running["expires"], "own" if running["own"] else "self-signed",
                       running["fingerprint"][:23]])
    try:
        comment_repo.notify_once(g.conn, g.user["id"], "certificate", detail)
    except sqlite3.Error:
        logger.exception("Could not add the certificate reminder")   # the next poll tries again


def _remind_of_due_items() -> None:
    """Your reminders and cards coming due, once each (see reminders.py)."""
    try:
        reminder_repo.due_notices(g.conn, g.user["id"])
    except sqlite3.Error:
        logger.exception("Could not add due reminders")   # the next poll tries again


@bp.get("/notifications")
def list_notifications():
    """The signed-in user's newest notifications and unread count. `?limit=` 1-100."""
    try:
        limit = int(request.args.get("limit", NOTIFICATIONS_DEFAULT))
    except ValueError:
        limit = NOTIFICATIONS_DEFAULT
    limit = max(1, min(limit, NOTIFICATIONS_MAX))
    _remind_of_certificate_expiry()
    _remind_of_due_items()
    return jsonify(comment_repo.list_notifications(g.conn, g.user["id"], limit))


@bp.post("/notifications/read")
def mark_notifications_read():
    """Mark notifications read: {"ids": [...]} or {} for all of yours."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object.")
    marked = comment_repo.mark_read(g.conn, g.user["id"], data.get("ids"))
    return jsonify(marked=marked)
