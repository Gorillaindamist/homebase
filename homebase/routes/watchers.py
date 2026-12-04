"""Card watcher API endpoints (mounted at /api by app.py). See features/watchers.py."""

import logging

from flask import Blueprint, abort, g, jsonify, request

from homebase.features import activity
from homebase.features import cards as card_repo
from homebase.features import comments as comment_repo
from homebase.features import watchers as watcher_repo

logger = logging.getLogger("homebase")

bp = Blueprint("watchers", __name__)


def _card_or_404(card_id: int) -> dict:
    card = card_repo.get_card(g.conn, card_id)
    if card is None:
        abort(404, description="Card not found.")
    return card


@bp.get("/cards/<int:card_id>/watchers")
def list_watchers(card_id: int):
    _card_or_404(card_id)
    return jsonify(watcher_repo.list_for(g.conn, card_id))


@bp.post("/cards/<int:card_id>/watchers")
def add_watcher(card_id: int):
    """Watch a card: {} for yourself, or {"user_id": n} to add someone (they're notified)."""
    card = _card_or_404(card_id)
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        abort(400, description="Request body must be a JSON object.")
    user_id = data.get("user_id", g.user["id"])
    user, added = watcher_repo.add(g.conn, card_id, user_id, g.user["id"])
    if added:
        activity.record("card.watch", card_id=card_id, title=card["title"], watcher=user["username"])
        try:
            comment_repo.notify(g.conn, user["id"], g.user["id"], "watch_added", card_id)
        except Exception:
            g.conn.rollback()
            logger.exception("Could not notify the new watcher of card %s", card_id)
    return jsonify(watcher_repo.list_for(g.conn, card_id)), 201 if added else 200


@bp.delete("/cards/<int:card_id>/watchers/<int:user_id>")
def remove_watcher(card_id: int, user_id: int):
    """Stop watching: yourself, or someone else if you created the card, added them, or are an admin."""
    card = _card_or_404(card_id)
    watcher = watcher_repo.get(g.conn, card_id, user_id)
    if watcher is None:
        abort(404, description="Not watching this card.")
    me = g.user["id"]
    if me != user_id and me != card.get("created_by") and me != watcher["added_by"] and g.user["role"] != "admin":
        abort(403, description="Only they, the card's creator, whoever added them, or an administrator can remove a watcher.")
    watcher_repo.remove(g.conn, card_id, user_id)
    name = g.conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
    activity.record("card.unwatch", card_id=card_id, title=card["title"], watcher=name["username"] if name else None)
    return jsonify(watcher_repo.list_for(g.conn, card_id))
