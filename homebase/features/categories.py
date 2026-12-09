"""Category repository: all category database access and business rules.

Categories are user-defined card labels: they are created, renamed, and
deleted from the application itself (see routes/categories.py) and stored
in their own table, so the list persists across restarts. Cards and ideas
reference a category by its stored name; renaming and deleting a category
keeps them in sync inside the same transaction.

All SQL for categories lives here, like cards.py.
"""

import sqlite3
from typing import Any, Optional

from homebase import config, database
from homebase.common.clock import utcnow_iso
from homebase.common.errors import ValidationError


def list_categories(conn: sqlite3.Connection) -> list[dict]:
    """All categories with a live card count, sorted by name."""
    rows = conn.execute(
        """
        SELECT c.id, c.name, c.color, COUNT(k.id) AS card_count
        FROM categories c
        LEFT JOIN cards k ON k.category = c.name AND k.deleted_at IS NULL
        GROUP BY c.id
        ORDER BY c.name COLLATE NOCASE
        """
    ).fetchall()
    return [dict(row) for row in rows]


def get_category(conn: sqlite3.Connection, category_id: int) -> Optional[dict]:
    row = conn.execute(
        "SELECT * FROM categories WHERE id = ?", (category_id,)
    ).fetchone()
    return dict(row) if row else None


def _validate_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("name is required and must be a non-empty string.")
    name = name.strip()
    if len(name) > config.CATEGORY_MAX_LENGTH:
        raise ValidationError(
            f"name must be at most {config.CATEGORY_MAX_LENGTH} characters."
        )
    return name


def _validate_color(color: Any) -> str:
    if color not in config.CATEGORY_COLORS:
        raise ValidationError(
            "color must be one of: " + ", ".join(config.CATEGORY_COLORS) + "."
        )
    return color


def _least_used_color(conn: sqlite3.Connection) -> str:
    """The palette color used by the fewest categories (earliest on a tie)."""
    counts = {color: 0 for color in config.CATEGORY_COLORS}
    for row in conn.execute("SELECT color FROM categories"):
        if row["color"] in counts:
            counts[row["color"]] += 1
    return min(config.CATEGORY_COLORS, key=lambda color: counts[color])


def _find_by_name(conn: sqlite3.Connection, name: str) -> Optional[str]:
    """Case-insensitive lookup; returns the stored (canonical) name."""
    row = conn.execute(
        "SELECT name FROM categories WHERE name = ?", (name,)
    ).fetchone()
    return row["name"] if row else None


def create_category(conn: sqlite3.Connection, name: Any, color: Any = None) -> dict:
    """Create a category. Fails if an equal name (case-insensitive) exists.

    Without a color, it gets the least-used palette color, so categories
    stay distinct without anyone choosing.
    """
    clean_name = _validate_name(name)
    clean_color = _least_used_color(conn) if color is None else _validate_color(color)
    existing = _find_by_name(conn, clean_name)
    if existing is not None:
        raise ValidationError(f"A category named {existing!r} already exists.")
    try:
        with database.transaction(conn):
            cursor = conn.execute(
                "INSERT INTO categories (name, created_at, color) VALUES (?, ?, ?)",
                (clean_name, utcnow_iso(), clean_color),
            )
    except sqlite3.IntegrityError:
        # Lost a race: another request created this name between the check
        # above and the insert (the UNIQUE constraint caught it). Report it
        # as a validation error (400), not a server error (500).
        raise ValidationError(
            f"A category named {clean_name!r} already exists."
        ) from None
    return get_category(conn, cursor.lastrowid)


_UNSET = object()


def update_category(
    conn: sqlite3.Connection, category_id: int, name: Any = _UNSET, color: Any = _UNSET
) -> Optional[dict]:
    """Rename and/or recolor a category. A rename moves every card that used the old name."""
    if name is _UNSET and color is _UNSET:
        raise ValidationError("Provide name and/or color.")
    clean_name = None if name is _UNSET else _validate_name(name)
    clean_color = None if color is _UNSET else _validate_color(color)
    category = get_category(conn, category_id)
    if category is None:
        return None
    if clean_name is None:
        clean_name = category["name"]
    existing = _find_by_name(conn, clean_name)
    if existing is not None and existing != category["name"]:
        raise ValidationError(f"A category named {existing!r} already exists.")
    try:
        conn.execute("UPDATE categories SET name = ?, color = ? WHERE id = ?",
                     (clean_name, clean_color or category["color"], category_id))
        # Cards store the category name, so follow the rename in the same
        # transaction; no card is left pointing at the old name.
        conn.execute(
            "UPDATE cards SET category = ?, updated_at = ? WHERE category = ?",
            (clean_name, utcnow_iso(), category["name"]),
        )
        conn.execute("UPDATE ideas SET category = ? WHERE category = ?", (clean_name, category["name"]))
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    return get_category(conn, category_id)


def delete_category(conn: sqlite3.Connection, category_id: int) -> bool:
    """Delete a category and clear it from the cards that used it.

    Returns False if the category does not exist.
    """
    category = get_category(conn, category_id)
    if category is None:
        return False
    try:
        conn.execute(
            "UPDATE cards SET category = NULL, updated_at = ? WHERE category = ?",
            (utcnow_iso(), category["name"]),
        )
        conn.execute("UPDATE ideas SET category = NULL WHERE category = ?", (category["name"],))
        conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    return True
