"""Category API endpoints (mounted at /api by app.py).

Categories are user-defined: created/renamed/deleted from the application
itself and persisted in the categories table (see categories.py).
"""

import logging

from flask import Blueprint, abort, g, jsonify, request

import categories as category_repo
from cards import CardValidationError
from auth import admin_required

logger = logging.getLogger("kanban")

bp = Blueprint("categories", __name__)


def _json_object() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise CardValidationError("Request body must be a JSON object.")
    return data


@bp.get("/categories")
def list_categories():
    """All categories with a live card count, in the order the frontend shows."""
    return jsonify(category_repo.list_categories(g.conn))


@bp.post("/categories")
@admin_required
def create_category():
    data = _json_object()
    category = category_repo.create_category(g.conn, data.get("name"))
    logger.info("Category created: id=%s name=%r", category["id"], category["name"])
    return jsonify(category), 201


@bp.put("/categories/<int:category_id>")
@admin_required
def rename_category(category_id: int):
    """Rename a category; cards using the old name follow the new name."""
    data = _json_object()
    category = category_repo.rename_category(g.conn, category_id, data.get("name"))
    if category is None:
        abort(404, description="Category not found.")
    logger.info("Category renamed: id=%s name=%r", category_id, category["name"])
    return jsonify(category)


@bp.delete("/categories/<int:category_id>")
@admin_required
def delete_category(category_id: int):
    """Delete a category; cards using it are left without a category."""
    if not category_repo.delete_category(g.conn, category_id):
        abort(404, description="Category not found.")
    logger.info("Category deleted: id=%s", category_id)
    return "", 204
