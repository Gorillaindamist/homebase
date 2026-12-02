"""Activity log API (mounted at /api by app.py). Administrators only."""

from flask import Blueprint, jsonify, request

from homebase.features import activity
from homebase.features.auth import admin_required

bp = Blueprint("activity", __name__)

DEFAULT_LIMIT = 200
MAX_LIMIT = 1000


@bp.get("/activity")
@admin_required
def list_activity():
    """Most recent activity entries, newest first. `?limit=` (1-1000, default 200)."""
    try:
        limit = int(request.args.get("limit", DEFAULT_LIMIT))
    except ValueError:
        limit = DEFAULT_LIMIT
    limit = max(1, min(limit, MAX_LIMIT))
    return jsonify(activity.recent(limit))
