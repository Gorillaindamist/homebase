"""Category API endpoints (mounted at /api by app.py).

Categories are user-defined: created/renamed/deleted from the application
itself and persisted in the categories table (see categories.py).
"""

import logging

from flask import Blueprint, abort, g, jsonify, request

from homebase.features import activity
from homebase.features import categories as category_repo
from homebase.features.auth import admin_required
from homebase.features.cards import CardValidationError

logger = logging.getLogger("homebase")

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
    category = category_repo.create_category(g.conn, data.get("name"), data.get("color"))
    logger.info("Category created: id=%s name=%r", category["id"], category["name"])
    activity.record("category.create", category_id=category["id"], name=category["name"],
                    color=category["color"])
    return jsonify(category), 201


@bp.put("/categories/<int:category_id>")
@admin_required
def rename_category(category_id: int):
    """Rename and/or recolor a category ({"name"?, "color"?}).

    Cards using the old name follow the new name.
    """
    data = _json_object()
    fields = {key: data[key] for key in ("name", "color") if key in data}
    before = category_repo.get_category(g.conn, category_id)
    category = category_repo.update_category(g.conn, category_id, **fields)
    if category is None:
        abort(404, description="Category not found.")
    logger.info("Category updated: id=%s name=%r color=%s",
                category_id, category["name"], category["color"])
    changes = {
        key: [before[key], category[key]]
        for key in ("name", "color")
        if before and before[key] != category[key]
    }
    if changes:
        activity.record("category.rename" if "name" in changes else "category.recolor",
                        category_id=category_id, name=category["name"], changes=changes)
    return jsonify(category)


@bp.delete("/categories/<int:category_id>")
@admin_required
def delete_category(category_id: int):
    """Delete a category; cards using it are left without a category."""
    before = category_repo.get_category(g.conn, category_id)
    if not category_repo.delete_category(g.conn, category_id):
        abort(404, description="Category not found.")
    logger.info("Category deleted: id=%s", category_id)
    activity.record("category.delete", category_id=category_id,
                    name=before["name"] if before else None)
    return "", 204
