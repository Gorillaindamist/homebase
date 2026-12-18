"""Epic API endpoints (mounted at /api by app.py).

Any signed-in user (AIs included) can list, create and edit epics; deleting
one is admin-only and leaves its cards in place, unlinked.
"""

import logging

from flask import Blueprint, abort, g, jsonify

from homebase.common.requests import json_object
from homebase.features import achievements as achievement_repo
from homebase.features import activity
from homebase.features import comments as comment_repo
from homebase.features import epics as epic_repo
from homebase.features.auth import admin_required

logger = logging.getLogger("homebase")

bp = Blueprint("epics", __name__)

# Derived values that never count as a change to the epic itself.
_NOT_CHANGES = {"id", "created_at", "updated_at", "created_by", "creator_name",
                "card_count", "done_count"}


def _changes(before: dict, after: dict) -> dict:
    return {
        key: [before.get(key), after.get(key)]
        for key in sorted(set(before) | set(after))
        if key not in _NOT_CHANGES and before.get(key) != after.get(key)
    }


def _notify_owner(before: dict, after: dict) -> None:
    """Tell a new owner the epic is theirs (never the person assigning it)."""
    owner = after.get("owner_id")
    if owner is None or owner == before.get("owner_id"):
        return
    try:
        comment_repo.notify(g.conn, owner, g.user["id"], "epic_assigned", None, epic_id=after["id"])
    except Exception:
        g.conn.rollback()
        logger.exception("Could not record notification for epic %s", after.get("id"))


@bp.get("/epics")
def list_epics():
    return jsonify(epic_repo.list_epics(g.conn))


@bp.get("/achievements")
def list_achievements():
    """Your hidden achievements: found ones in full, the rest hidden. Records any just earned."""
    return jsonify(achievement_repo.check(g.conn, g.user["id"]))


@bp.get("/epics/<int:epic_id>")
def get_epic(epic_id: int):
    epic = epic_repo.get_epic(g.conn, epic_id)
    if epic is None:
        abort(404, description="Project not found.")
    return jsonify(epic)


@bp.post("/epics")
def create_epic():
    epic = epic_repo.create_epic(g.conn, json_object(), g.user["id"])
    logger.info("Epic created: id=%s title=%r", epic["id"], epic["title"])
    activity.record("epic.create", epic_id=epic["id"], title=epic["title"],
                    changes=_changes({}, epic))
    _notify_owner({}, epic)
    return jsonify(epic), 201


@bp.put("/epics/<int:epic_id>")
def update_epic(epic_id: int):
    data = json_object()
    before = epic_repo.get_epic(g.conn, epic_id)
    epic = epic_repo.update_epic(g.conn, epic_id, data)
    if epic is None:
        abort(404, description="Project not found.")
    changes = _changes(before or {}, epic)
    if changes:
        activity.record("epic.update", epic_id=epic_id, title=epic["title"], changes=changes)
        _notify_owner(before or {}, epic)
    return jsonify(epic)


@bp.delete("/epics/<int:epic_id>")
@admin_required
def delete_epic(epic_id: int):
    before = epic_repo.get_epic(g.conn, epic_id)
    unlinked = epic_repo.delete_epic(g.conn, epic_id)
    if unlinked is None:
        abort(404, description="Project not found.")
    logger.info("Epic deleted: id=%s (unlinked %s cards)", epic_id, len(unlinked))
    # Keep the epic and the cards it had, so it can be rebuilt from the log.
    activity.record("epic.delete", epic_id=epic_id, title=before["title"] if before else None,
                    epic=before, unlinked_cards=unlinked)
    return "", 204
