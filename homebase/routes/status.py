"""Server status API (mounted at /api by app.py). Administrators only."""

from urllib.parse import urlsplit

from flask import Blueprint, Response, abort, current_app, g, jsonify, request

from homebase import config
from homebase.common.errors import ValidationError
from homebase.features import activity
from homebase.features.auth import admin_required
from homebase.system import certificates, restart, status, updates

bp = Blueprint("status", __name__)


@bp.get("/status")
@admin_required
def show_status():
    updates.current()   # logs the outcome of an update nobody watched
    certificate = current_app.config["HTTPS_CERTIFICATE"]
    data = status.collect(g.conn, current_app.config["DATABASE_PATH"])
    https = certificate and certificates.describe(config.HTTPS_DIR, certificate)
    return jsonify(
        **data,
        version=current_app.config["RELEASE_VERSION"],
        commit=current_app.config["INSTALLED_COMMIT"],
        can_restart=restart.supported(),
        https=https,
        warnings=status.warnings(data, https),
    )


def _running_certificate() -> dict:
    """What is being served. 404 on plain HTTP, so a key is never sent unencrypted."""
    certificate = current_app.config["HTTPS_CERTIFICATE"]
    if certificate is None:
        abort(404, description="Homebase isn’t serving HTTPS. Set HTTPS_PORT in .env first.")
    return certificate


@bp.get("/status/certificate")
@admin_required
def download_certificate():
    """What AIs and scripts should trust (public certificates; never a key)."""
    certificate = _running_certificate()
    if not certificate["trust"]:
        abort(404, description="Add your CA’s certificate first, or give AIs the one you already have.")
    name = "homebase-ca.crt" if certificate["own"] else "homebase.crt"
    return Response(certificate["trust"], mimetype="application/x-pem-file",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


@bp.post("/status/certificate/request")
@admin_required
def certificate_request():
    """A signing request for the owner's CA; its key stays on the server."""
    _running_certificate()
    try:
        csr = certificates.signing_request(config.HTTPS_DIR, config.HTTPS_HOSTS)
    except certificates.CertificateError as error:
        raise ValidationError(str(error)) from None
    activity.record("https.request")
    return jsonify(csr=csr)


@bp.put("/status/certificate")
@admin_required
def install_certificate():
    """Check and keep the owner's certificate. It is used after a restart."""
    _running_certificate()
    data = request.get_json(silent=True)
    fields = ("certificate", "key", "ca")
    if not isinstance(data, dict) or not all(isinstance(data.get(f, ""), str) for f in fields):
        raise ValidationError("certificate, key and ca must be text.")
    try:
        installed = certificates.install(config.HTTPS_DIR, urlsplit("//" + request.host).hostname or "",
                                         *(data.get(field, "") for field in fields))
    except certificates.CertificateError as error:
        raise ValidationError(str(error)) from None
    activity.record("https.install", name=installed["fingerprint"])
    return jsonify(certificates.describe(config.HTTPS_DIR, _running_certificate()))


@bp.delete("/status/certificate")
@admin_required
def remove_certificate():
    """Back to the self-signed certificate after a restart."""
    _running_certificate()
    if certificates.remove_own(config.HTTPS_DIR):
        activity.record("https.remove")
    return jsonify(certificates.describe(config.HTTPS_DIR, _running_certificate()))


@bp.post("/status/certificate/ca")
@admin_required
def make_ca():
    """Make Homebase's own CA, so phones can trust the board. Used after a restart."""
    _running_certificate()
    try:
        fingerprint = certificates.make_ca(config.HTTPS_DIR, config.HTTPS_HOSTS)
    except certificates.CertificateError as error:
        raise ValidationError(str(error)) from None
    activity.record("https.ca", name=fingerprint)
    return jsonify(certificates.describe(config.HTTPS_DIR, _running_certificate()))


@bp.delete("/status/certificate/ca")
@admin_required
def remove_ca():
    """Back to the self-signed certificate after a restart; phones stop trusting the board."""
    _running_certificate()
    if certificates.remove_ca(config.HTTPS_DIR):
        activity.record("https.ca_remove")
    return jsonify(certificates.describe(config.HTTPS_DIR, _running_certificate()))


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
