"""The assistant's API (mounted at /api by app.py). See features/assistant.py.

Only for people signed in with a password: a key has the API itself, and through
an admin's session an AI could read what its own key may not.
"""

from flask import Blueprint, abort, current_app, g, jsonify

from homebase.common.requests import json_object
from homebase.features import activity, ai_servers, assistant, briefing
from homebase.features.auth import admin_required
from homebase.features.push import rate_limited

bp = Blueprint("assistant", __name__)
ASK_LIMIT = (60, 600)   # questions per person, in this many seconds


@bp.before_request
def browser_sessions_only():
    if "api_key_id" in g.user.keys():
        abort(403, description="The assistant is for people signed in with a browser, not API keys.")


@bp.errorhandler(ai_servers.AiError)
def ai_failed(error):
    return jsonify(error=str(error)), 502


@bp.get("/assistant")
def show():
    """The AIs to pick from, the default one first. None: no chat button."""
    return jsonify(servers=ai_servers.choices(g.conn))


def _limit():
    wait = rate_limited(g.conn, f"assistant:{g.user['id']}", ASK_LIMIT)
    if wait:
        response = jsonify(error="That's a lot of questions. Try again in a few minutes.")
        response.status_code = 429
        response.headers["Retry-After"] = str(wait)
        abort(response)


@bp.post("/assistant/ask")
def ask():
    _limit()
    return jsonify(assistant.ask(g.conn, g.user, json_object()))


@bp.get("/assistant/briefing")
def show_briefing():
    """Home's briefing: what Homebase knows now, and what the AI added today, if it has."""
    return jsonify(briefing.show(g.conn, g.user, current_app.config["HTTPS_CERTIFICATE"]))


@bp.post("/assistant/briefing")
def write_briefing():
    """Have the AI add to it (again). Home asks once a day, and when someone presses Ask AI again."""
    _limit()
    briefing.write(g.conn, g.user)
    return show_briefing()


@bp.get("/assistant/servers")
@admin_required
def servers():
    return jsonify(ai_servers.public(g.conn))


def _save(server_id=None):
    try:
        saved = ai_servers.save(g.conn, json_object(), server_id)
    except LookupError:
        abort(404, description="That AI is no longer set up.")
    activity.record("assistant.server.save", name=saved["name"])
    return jsonify(saved), 201 if server_id is None else 200


@bp.post("/assistant/servers")
@admin_required
def add_server():
    """{"name", "address", "model", "api_key"}: only the address is needed."""
    return _save()


@bp.put("/assistant/servers/<int:server_id>")
@admin_required
def change_server(server_id: int):
    return _save(server_id)


@bp.post("/assistant/servers/<int:server_id>/default")
@admin_required
def make_default(server_id: int):
    try:
        name = ai_servers.make_default(g.conn, server_id)
    except LookupError:
        abort(404, description="That AI is no longer set up.")
    activity.record("assistant.server.default", name=name)
    return "", 204


@bp.delete("/assistant/servers/<int:server_id>")
@admin_required
def delete_server(server_id: int):
    try:
        name = ai_servers.delete(g.conn, server_id)
    except LookupError:
        abort(404, description="That AI is no longer set up.")
    activity.record("assistant.server.delete", name=name)
    return "", 204
