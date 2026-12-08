"""Ideas endpoints (mounted at /api by app.py). See ideas.py for the rules."""

from flask import Blueprint, abort, g, jsonify, request

from homebase.common.requests import json_object
from homebase.features import activity, ideas

bp = Blueprint("ideas", __name__)


def _visible_or_404(idea_id: int) -> dict:
    idea = ideas.get_idea(g.conn, idea_id, g.user["id"])
    if idea is None:
        abort(404, description="Idea not found.")
    return idea


def _own_or_403(idea_id: int) -> dict:
    idea = _visible_or_404(idea_id)
    if idea["created_by"] != g.user["id"]:
        abort(403, description="Only the person who wrote an idea can change it.")
    return idea


def _log(action: str, idea: dict, **extra) -> None:
    """Private ideas go in the Activity log without their title."""
    details = {"idea_id": idea["id"], **extra}
    if not idea["private"]:
        details["title"] = idea["title"]
    activity.record(action, **details)


@bp.get("/ideas")
def list_ideas():
    """?scope=all (default: yours and everyone's public ones) or ?scope=mine."""
    return jsonify(ideas.list_ideas(g.conn, g.user["id"], request.args.get("scope", "all")))


@bp.post("/ideas")
def create_idea():
    idea = ideas.create_idea(g.conn, json_object(), g.user["id"])
    _log("idea.create", idea)
    return jsonify(idea), 201


@bp.get("/ideas/<int:idea_id>")
def get_idea(idea_id: int):
    return jsonify(_visible_or_404(idea_id))


@bp.put("/ideas/<int:idea_id>")
def update_idea(idea_id: int):
    idea = ideas.update_idea(g.conn, _own_or_403(idea_id), json_object(), g.user["id"])
    _log("idea.update", idea)
    return jsonify(idea)


@bp.put("/ideas/<int:idea_id>/position")
def move_idea(idea_id: int):
    """{"x": 0-1, "y": pixels}: where it sits on your canvas. Any idea you can
    see; only your own layout changes. Not in the Activity log (it's layout)."""
    return jsonify(ideas.move_idea(g.conn, _visible_or_404(idea_id), json_object(), g.user["id"]))


@bp.delete("/ideas/<int:idea_id>")
def delete_idea(idea_id: int):
    """Your own ideas; admins may also delete someone's public one."""
    idea = _visible_or_404(idea_id)
    if idea["created_by"] != g.user["id"] and g.user["role"] != "admin":
        abort(403, description="Only the person who wrote an idea, or an admin, can delete it.")
    ideas.delete_idea(g.conn, idea_id)
    _log("idea.delete", idea)
    return "", 204


@bp.post("/ideas/<int:idea_id>/start")
def start_idea(idea_id: int):
    """Make a card from the idea; returns {"idea": ..., "card": ...}."""
    idea, card = ideas.start_idea(g.conn, _own_or_403(idea_id), g.user["id"])
    _log("idea.start", idea, card_id=card["id"])
    activity.record("card.create", card_id=card["id"], title=card["title"],
                    changes=activity.card_changes({}, card))
    return jsonify(idea=idea, card=card), 201
