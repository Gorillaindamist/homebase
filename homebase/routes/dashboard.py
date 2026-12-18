"""The dashboard screen's data (mounted at /api by app.py). See features/dashboard.py."""

from flask import Blueprint, g, jsonify

from homebase.features import dashboard

bp = Blueprint("dashboard", __name__)


@bp.get("/dashboard")
def show():
    """Anyone signed in: it holds nothing private. (Every answer carries the version, so a screen
    left on for weeks reloads itself after an update: see api.js.)"""
    return jsonify(dashboard.show(g.conn))
