"""Phone notification API (mounted at /api by app.py). See features/push.py.

Only for people signed in with a password, in a browser: a device belongs to a
browser session, so API keys get 403. Sign-in, CSRF and the session checks are
the same as everywhere else (auth.load_user_and_authorize). Every device route
looks the device up with the caller's user id, so someone else's device answers
404, as if it didn't exist.
"""

from flask import Blueprint, abort, current_app, g, jsonify, request, session

from homebase.common.requests import json_object
from homebase.features import push, push_keys

bp = Blueprint("push", __name__)


@bp.before_request
def browser_sessions_only():
    if request.headers.get("Authorization", "").startswith("Bearer "):
        abort(403, description="Phone notifications are for people signed in with a browser, not API keys.")


def _limit(name: str, limit: tuple[int, int]):
    wait = push.rate_limited(g.conn, f"push:{name}:{g.user['id']}", limit)
    if wait:
        response = jsonify(error="Too many requests. Try again in a few minutes.")
        response.status_code = 429
        response.headers["Retry-After"] = str(wait)
        abort(response)


def _push_dir():
    return current_app.config["PUSH_DIR"]


@bp.get("/push/config")
def push_config():
    reason = push_keys.disabled_reason()
    key = None
    if reason is None:
        try:
            key = push_keys.public_key(_push_dir())
        except OSError:
            current_app.logger.exception("Could not read the push notification key")
            reason = "The server could not read its notification key. See the server log."
    return jsonify(enabled=reason is None, reason=reason, public_key=key,
                   device_id=session.get("push_device_id"))


@bp.get("/push/devices")
def list_devices():
    return jsonify(devices=push.list_devices(g.conn, g.user["id"]), current=session.get("push_device_id"))


@bp.get("/push/preferences")
def get_preferences():
    """Which kinds of notification reach your phones (all your devices; the bell keeps everything)."""
    return jsonify(types=push.preferences(g.conn, g.user))


@bp.put("/push/preferences")
def put_preferences():
    """{type: true/false, ...}: only the types given change."""
    return jsonify(types=push.set_preferences(g.conn, g.user, json_object()))


@bp.post("/push/subscribe")
def subscribe():
    reason = push_keys.disabled_reason()
    if reason:
        abort(409, description=reason)
    data = json_object()
    _limit("change", push.LIMIT_CHANGES)
    device = push.subscribe(g.conn, g.user["id"], data)
    session["push_device_id"] = device["id"]
    return jsonify(device), 201


@bp.patch("/push/devices/<int:device_id>")
def update_device(device_id):
    data = json_object()
    _limit("change", push.LIMIT_CHANGES)
    device = push.update_device(g.conn, g.user["id"], device_id, data)
    if device is None:
        abort(404, description="Device not found.")
    return jsonify(device)


@bp.delete("/push/devices/<int:device_id>")
def delete_device(device_id):
    _limit("change", push.LIMIT_CHANGES)
    reason = "turned off on this device" if session.get("push_device_id") == device_id else "removed in Profile"
    if not push.delete_device(g.conn, g.user["id"], device_id, reason):
        abort(404, description="Device not found.")
    if session.get("push_device_id") == device_id:
        session.pop("push_device_id", None)
    return "", 204


@bp.post("/push/test")
def send_test():
    """A test alert to this browser only: the device it registered in this session."""
    reason = push_keys.disabled_reason()
    if reason:
        abort(409, description=reason)
    device = push.get_device(g.conn, g.user["id"], session.get("push_device_id"))
    if device is None:
        abort(409, description="Turn on notifications on this device first.")
    _limit("test", push.LIMIT_TEST)
    result = push.send_test(g.conn, device, _push_dir())
    if result.status is not None and 200 <= result.status < 300:
        return jsonify(sent=True)
    if result.status in (404, 410):
        session.pop("push_device_id", None)
        return jsonify(sent=False, error="This device's subscription has expired. Turn notifications on again."), 502
    if result.status is not None:
        return jsonify(sent=False, error=f"The push service didn't accept it ({result.status}): "
                       f"{(result.error or '').strip()[:200]}"), 502
    if (result.error or "").startswith("refused:"):
        return jsonify(sent=False, error="Homebase couldn't send it: "
                       + result.error.removeprefix("refused:").strip()), 502
    return jsonify(sent=False, error=f"Couldn't reach the push service: {result.error}"), 502
