"""Server status API (mounted at /api by app.py). Administrators only."""

from flask import Blueprint, current_app, g, jsonify

import config
import status
import updates
from auth import admin_required, browser_admin_required

bp = Blueprint("status", __name__)


@bp.get("/status")
@admin_required
def show_status():
    updates.current()   # logs the outcome of an update nobody watched
    return jsonify(
        **status.collect(g.conn, current_app.config["DATABASE_PATH"]),
        commit=current_app.config["INSTALLED_COMMIT"],
    )


@bp.post("/status/check-update")
@admin_required
def check_update():
    """Ask GitHub whether main has newer commits. Changes nothing here."""
    try:
        return jsonify(status.check_for_update(
            current_app.config["INSTALLED_COMMIT"], config.UPDATE_REPO))
    except status.UpdateCheckError as error:
        return jsonify(error=str(error)), 502


@bp.get("/status/update")
@admin_required
def update_progress():
    return jsonify(updates.current())


@bp.post("/status/update")
@browser_admin_required
def request_update():
    """Ask the host to install the latest main. Takes no input."""
    try:
        return jsonify(updates.request_update()), 202
    except updates.UpdateRefused as error:
        return jsonify(error=str(error)), 409
