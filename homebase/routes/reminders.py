"""Reminder and Home tab API endpoints (mounted at /api by app.py).

Reminders are private: every endpoint works on the signed-in user's own
reminders (an API key acts for the user it belongs to). Another user's
reminder answers 404, as if it didn't exist.
"""

import logging

from flask import Blueprint, abort, g, jsonify, request

from homebase.common.errors import ValidationError
from homebase.common.requests import json_object
from homebase.features import activity, auth
from homebase.features import momentum as momentum_repo
from homebase.features import my_day as my_day_repo
from homebase.features import reminders as reminder_repo
from homebase.routes import cards as card_routes

logger = logging.getLogger("homebase")

bp = Blueprint("reminders", __name__)

HOME_ACTIVITY_DEFAULT = 20
HOME_ACTIVITY_MAX = 50
# How far back in the activity log the Home tab looks for changes to your cards.
HOME_ACTIVITY_SCANNED = 500


@bp.get("/reminders")
def list_reminders():
    """Your reminders, soonest first. `?done=1` includes finished ones; `?card_id=` only one card's."""
    include_done = request.args.get("done") in ("1", "true")
    card_id = request.args.get("card_id")
    if card_id is not None and not card_id.isdigit():
        raise ValidationError("card_id must be a card id.")
    return jsonify(reminder_repo.list_for(g.conn, g.user["id"], include_done,
                                          int(card_id) if card_id is not None else None))


@bp.post("/reminders")
def create_reminder():
    """{"title", "remind_on": "YYYY-MM-DD", "note"?, "repeat"?, "card_id"?}"""
    reminder = reminder_repo.create(g.conn, g.user["id"], json_object())
    activity.record("reminder.create", reminder_id=reminder["id"])   # no title: reminders are private
    return jsonify(reminder), 201


@bp.patch("/reminders/<int:reminder_id>")
def update_reminder(reminder_id: int):
    """Change any of {"title", "note", "remind_on", "repeat", "card_id", "done": true/false}.

    Done on a repeating reminder moves it to its next date.
    """
    data = json_object()
    reminder = reminder_repo.update(g.conn, g.user["id"], reminder_id, data)
    if reminder is None:
        abort(404, description="Reminder not found.")
    activity.record("reminder.update", reminder_id=reminder_id,
                    fields=sorted(key for key in data
                                  if key in ("title", "note", "remind_on", "repeat", "card_id", "done")))
    return jsonify(reminder)


@bp.post("/reminders/<int:reminder_id>/card")
def reminder_to_card(reminder_id: int):
    """Turn a reminder into a card, due on the reminder's date and yours by default.

    The body may give any POST /api/cards field (what the person set in the
    New card dialog); the reminder fills in title, description and due_date.
    The reminder is then done (a repeating one moves to its next date) and
    links to the new card. Returns {"card", "reminder"}.
    """
    auth.require_key_permission("cards")   # besides reminders
    reminder = reminder_repo.get(g.conn, g.user["id"], reminder_id)
    if reminder is None:
        abort(404, description="Reminder not found.")
    data = request.get_json(silent=True)
    if data is not None and not isinstance(data, dict):
        raise ValidationError("The body must be a JSON object of card fields.")
    card = card_routes.create_from({"title": reminder["title"], "description": reminder["note"],
                                    "due_date": reminder["remind_on"], **(data or {})},
                                   reminder_id=reminder_id)
    logger.info("Card created from reminder %s: id=%s", reminder_id, card["id"])
    reminder = reminder_repo.update(g.conn, g.user["id"], reminder_id, {"card_id": card["id"], "done": True})
    return jsonify(card=card, reminder=reminder), 201


@bp.delete("/reminders/<int:reminder_id>")
def delete_reminder(reminder_id: int):
    reminder = reminder_repo.delete(g.conn, g.user["id"], reminder_id)
    if reminder is None:
        abort(404, description="Reminder not found.")
    activity.record("reminder.delete", reminder_id=reminder_id)
    return "", 204


def _home_entry(entry: dict, title: str) -> dict:
    """The part of a log entry anyone may see: never comment text or old values."""
    out = {
        "ts": entry.get("ts"),
        "user": entry.get("user"),
        "action": entry.get("action"),
        "card_id": entry.get("card_id"),
        "title": title,
    }
    changes = entry.get("changes")
    if isinstance(changes, dict):
        out["fields"] = sorted(changes)
        status = changes.get("status")
        if entry.get("action") == "card.move" and isinstance(status, list) and len(status) == 2:
            out["status"] = status[1]
    return out


@bp.get("/home/momentum")
def home_momentum():
    """Your cards finished each day this week, and this week against last (Home's Momentum)."""
    return jsonify(momentum_repo.momentum(g.conn, g.user["id"]))


@bp.get("/home/my-day")
def home_my_day():
    """Today's tasks: how many, in progress, completed and left, for the server's date (Home's My day)."""
    return jsonify(my_day_repo.my_day(g.conn, g.user["id"]))


@bp.get("/home/activity")
def home_activity():
    """Recent changes other people made to cards you own or watch, newest first. `?limit=` 1-50."""
    try:
        limit = int(request.args.get("limit", HOME_ACTIVITY_DEFAULT))
    except ValueError:
        limit = HOME_ACTIVITY_DEFAULT
    limit = max(1, min(limit, HOME_ACTIVITY_MAX))
    owned = {
        row["id"]: row["title"]
        for row in g.conn.execute(
            """
            SELECT id, title FROM cards
            WHERE deleted_at IS NULL AND (owner_id = ? OR id IN (SELECT card_id FROM card_watchers WHERE user_id = ?))
            """,
            (g.user["id"], g.user["id"]),
        )
    }
    out = []
    if owned:
        me = g.user["username"].lower()
        for entry in activity.recent(HOME_ACTIVITY_SCANNED):
            card_id = entry.get("card_id")
            if not isinstance(card_id, int) or card_id not in owned:
                continue
            if not str(entry.get("action", "")).startswith(("card.", "comment.")) or \
                    entry.get("action") in ("card.watch", "card.unwatch"):
                continue
            if str(entry.get("user") or "").lower() == me:
                continue
            out.append(_home_entry(entry, owned[card_id]))
            if len(out) >= limit:
                break
    return jsonify(out)
