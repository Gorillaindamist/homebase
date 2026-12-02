"""Server status API (mounted at /api by app.py). Administrators only."""

from flask import Blueprint, Response, abort, current_app, g, jsonify

import config
import restart
import status
import updates
from auth import admin_required

bp = Blueprint("status", __name__)


@bp.get("/status")
@admin_required
def show_status():
    updates.current()   # logs the outcome of an update nobody watched
    certificate = current_app.config["HTTPS_CERTIFICATE"]
    return jsonify(
        **status.collect(g.conn, current_app.config["DATABASE_PATH"]),
        commit=current_app.config["INSTALLED_COMMIT"],
        can_restart=restart.supported(),
        certificate_fingerprint=certificate and certificate["fingerprint"],
    )


@bp.get("/status/certificate")
@admin_required
def download_certificate():
    """The self-signed certificate (public; never the key), for AIs to trust."""
    certificate = current_app.config["HTTPS_CERTIFICATE"]
    if certificate is None:
        abort(404, description="This server has no self-signed certificate to download.")
    return Response(certificate["pem"], mimetype="application/x-pem-file",
                    headers={"Content-Disposition": "attachment; filename=homebase.crt"})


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
@admin_required
def request_update():
    """Ask the host to install the latest main. Takes no input."""
    try:
        return jsonify(updates.request_update()), 202
    except updates.UpdateRefused as error:
        return jsonify(error=str(error)), 409


@bp.post("/status/restart")
@admin_required
def restart_app():
    """Restart Homebase (not the machine it runs on)."""
    try:
        restart.restart()
    except restart.RestartRefused as error:
        return jsonify(error=str(error)), 409
    return jsonify(state="restarting"), 202
