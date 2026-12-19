"""The API's new names: /api/tasks, /api/projects and /api/notes.

Inside, Homebase still says cards, epics and ideas (tables, routes, the web page).
A request to a new path is sent on to the old route with its JSON fields renamed
back, and its JSON answer comes out with the new names. The old paths answer
exactly as before, so older scripts and AIs keep working.
shortcut: old paths stay for a release; drop them by renaming the routes for real.
"""

import io
import json
import re

# Old field name -> new field name.
FIELDS = {
    "card": "task", "cards": "tasks", "epic": "project", "epics": "projects", "idea": "note",
    "card_id": "task_id", "card_ids": "task_ids", "epic_id": "project_id", "idea_id": "note_id",
    "card_count": "task_count", "card_title": "task_title", "card_status": "task_status",
    "epic_title": "project_title", "epic_assigned": "project_assigned",
    "epic_archived_at": "project_archived_at", "card_deleted_at": "task_deleted_at",
    "from_idea": "from_note",
}
BACK = {new: old for old, new in FIELDS.items()}
# POST /api/notes/<id>/start {"as": "task" | "project"}.
AS_BACK = {"task": "card", "project": "epic"}

# Only these paths are renamed: reminders, the dashboard and the rest keep their own words.
_PATHS = [
    (re.compile(r"^/api/tasks(?=/|$)"), "/api/cards"),
    (re.compile(r"^/api/projects(?=/|$)"), "/api/epics"),
    (re.compile(r"^/api/notes(?=/|$)"), "/api/ideas"),
    (re.compile(r"^/api/archive/projects$"), "/api/archive/epics"),
    (re.compile(r"^/api/automation/tasks/"), "/api/automation/cards/"),
]
FLAG = "homebase.new_names"
MAX_BODY = 64 * 1024   # app.py's MAX_CONTENT_LENGTH


def rename(value, names: dict):
    """A copy of decoded JSON with every dict key found in `names` renamed."""
    if isinstance(value, dict):
        return {names.get(key, key): rename(item, names) for key, item in value.items()}
    if isinstance(value, list):
        return [rename(item, names) for item in value]
    return value


def old_path(path: str) -> str | None:
    for pattern, old in _PATHS:
        if pattern.match(path):
            return pattern.sub(old, path, count=1)
    return None


class Middleware:
    """WSGI: sends a new path to the old route, with its JSON body renamed back."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        path = old_path(environ.get("PATH_INFO", ""))
        if path:
            environ["PATH_INFO"], environ[FLAG] = path, True
            if environ.get("CONTENT_TYPE", "").startswith("application/json"):
                _rename_body(environ)
        return self.wsgi_app(environ, start_response)


def _rename_body(environ) -> None:
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return
    if length > MAX_BODY:
        return   # Flask refuses it as too large; don't read it into memory first
    raw = environ["wsgi.input"].read(length) if length else b""
    try:
        data = rename(json.loads(raw), BACK)
    except ValueError:
        data = None   # not JSON: the route answers with its own error
    if isinstance(data, dict) and data.get("as") in AS_BACK:
        data["as"] = AS_BACK[data["as"]]
    body = raw if data is None else json.dumps(data).encode()
    environ["wsgi.input"], environ["CONTENT_LENGTH"] = io.BytesIO(body), str(len(body))


def rename_response(request, response):
    """after_request: a new path's JSON answer uses the new names."""
    if request.environ.get(FLAG) and response.is_json:
        response.set_data(json.dumps(rename(response.get_json(), FIELDS)))
    return response
