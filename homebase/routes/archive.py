"""Archive endpoints (mounted at /api by app.py). See archive.py for the rules."""

import logging
from pathlib import Path

from flask import Blueprint, abort, current_app, g, jsonify, request, send_from_directory

from homebase.features import activity, archive
from homebase.features.auth import admin_required
from homebase.features.cards import CardValidationError

logger = logging.getLogger("homebase")

bp = Blueprint("archive", __name__)


def export_dir() -> Path:
    return Path(current_app.config["ARCHIVE_EXPORT_DIR"])


def run_auto_archive() -> None:
    """Archive old Done cards (throttled). Never fails the request that triggered it."""
    try:
        ids = archive.maybe_auto_archive(g.conn)
    except Exception:
        g.conn.rollback()
        logger.exception("Auto-archive failed")
        return
    if ids:
        logger.info("Auto-archived %d done cards", len(ids))
        activity.record("archive.auto", user="system", via="auto-archive", card_ids=ids)


def _int_arg(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(request.args.get(name, default))
    except ValueError:
        value = default
    return max(low, min(value, high))


@bp.get("/archive")
def list_archive():
    """Archived cards, newest first. ?q= search, ?limit= (1-200), ?offset=."""
    run_auto_archive()
    return jsonify(archive.list_archive(
        g.conn, request.args.get("q", ""),
        _int_arg("limit", 50, 1, archive.LIST_MAX), _int_arg("offset", 0, 0, 10**9)))


@bp.post("/cards/<int:card_id>/archive")
def archive_card(card_id: int):
    """Archive one card from the Done column."""
    card = archive.archive_card(g.conn, card_id, g.user["id"])
    if card is None:
        abort(404, description="Card not found.")
    activity.record("card.archive", card_id=card_id, title=card["title"])
    return jsonify(card)


@bp.post("/archive/<int:card_id>/restore")
def restore_card(card_id: int):
    """Put an archived card back on the board (end of its column)."""
    card = archive.restore_card(g.conn, card_id)
    if card is None:
        abort(404, description="That card isn't in the archive.")
    activity.record("card.unarchive", card_id=card_id, title=card["title"])
    return jsonify(card)


@bp.get("/archive/purge-preview")
@admin_required
def purge_preview():
    """How many archived cards a purge with ?before=YYYY-MM-DD would delete."""
    return jsonify(archive.purge_preview(g.conn, request.args.get("before")))


@bp.post("/archive/purge")
@admin_required
def purge():
    """Export, then delete, archived cards archived before {"before": "YYYY-MM-DD"}."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise CardValidationError("Request body must be a JSON object.")
    result = archive.export_and_purge(g.conn, data.get("before"), export_dir(), g.user["username"])
    if result["purged"]:
        logger.info("Purged %d archived cards; export %s", result["purged"], result["files"])
        activity.record("archive.purge", before=result["before"], card_ids=result["card_ids"],
                        files=result["files"])
    return jsonify(result)


@bp.get("/archive/exports")
@admin_required
def list_exports():
    return jsonify(archive.list_exports(export_dir()))


@bp.get("/archive/exports/<name>")
@admin_required
def download_export(name: str):
    if not archive.EXPORT_NAME_RE.match(name) or not (export_dir() / name).is_file():
        abort(404, description="Export not found.")
    return send_from_directory(export_dir(), name, as_attachment=True)
