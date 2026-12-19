"""The dashboard screen's data (mounted at /api by app.py). See features/dashboard.py."""

from flask import Blueprint, abort, current_app, g, jsonify, request, send_file

from homebase.common.clock import now_local
from homebase.common.requests import json_object
from homebase.features import activity, collections, dashboard, preferences

bp = Blueprint("dashboard", __name__)


@bp.get("/dashboard")
def show():
    """Anyone signed in: it holds nothing private. (Every answer carries the version, so a screen
    left on for weeks reloads itself after an update: see api.js.)"""
    return jsonify({**dashboard.show(g.conn), "background": collections.dashboard_background(g.conn, g.user["id"]),
                    "theme": preferences.get_preferences(g.conn, g.user["id"])["theme"]})


@bp.get("/dashboard/tasks/<int:card_id>")
def task(card_id: int):
    return jsonify(dashboard.task(g.conn, card_id) or abort(404, description="Task not found."))


@bp.get("/dashboard/calendar")
def calendar():
    """?month=2026-12 (default: this month): the month's dated tasks."""
    return jsonify(dashboard.calendar(g.conn, request.args.get("month") or now_local().strftime("%Y-%m")))


@bp.get("/dashboard/notes")
def shared_notes():
    """The shared notes board (no private notes), for the screen's Notes view."""
    return jsonify(dashboard.shared_notes(g.conn))


@bp.post("/dashboard/notes/<int:idea_id>/close")
def close_note(idea_id: int):
    """{"how": "done" or "removed"}: off the shared board; its writer gets a notification."""
    how = (request.get_json(silent=True) or {}).get("how")
    note = dashboard.close_note(g.conn, idea_id, how, g.user["id"]) or abort(404, description="Note not found.")
    activity.record("idea.delete", idea_id=idea_id, title=note["title"], how=how)
    return "", 204


@bp.get("/dashboard/photos")
def photos():
    """The screensaver's photos: ids from the shared folders ticked for this screen."""
    return jsonify(photos=collections.screen_photos(g.conn, g.user["id"]))


@bp.get("/dashboard/background")
def background():
    """This screen's background photo (its JPEG copy), or 404 when it has none. The page asks
    for it as ?id=<photo id> (from GET /api/dashboard), so a new one is a new address."""
    photo_id = collections.dashboard_background(g.conn, g.user["id"]) or abort(404, description="No background.")
    response = send_file(current_app.config["PHOTOS_DIR"] / f"{photo_id}.view.jpg", mimetype="image/jpeg")
    response.headers["Cache-Control"] = "private, max-age=86400"
    return response


@bp.get("/dashboard/photos/<int:photo_id>")
def photo(photo_id: int):
    """One of them, as Homebase's JPEG copy (no location). Never the original."""
    if not collections.on_screen(g.conn, g.user["id"], photo_id):
        abort(404, description="Not on this screen.")
    response = send_file(current_app.config["PHOTOS_DIR"] / f"{photo_id}.view.jpg", mimetype="image/jpeg")
    response.headers["Cache-Control"] = "private, max-age=86400"
    return response


@bp.post("/dashboard/notes")
def leave_note():
    """A note left on the screen: a public idea on everyone's Ideas canvas (or one person's)."""
    idea = dashboard.leave_note(g.conn, json_object(), g.user["id"])
    activity.record("idea.create", idea_id=idea["id"], title=idea["title"])
    return jsonify(idea), 201
