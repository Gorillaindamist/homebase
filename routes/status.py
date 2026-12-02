"""Server status API (mounted at /api by app.py). Administrators only."""

from flask import Blueprint, current_app, g, jsonify

import config
import status
from auth import admin_required

bp = Blueprint("status", __name__)


@bp.get("/status")
@admin_required
def show_status():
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
