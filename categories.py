"""Category repository: all category database access and business rules.

Categories are user-defined card labels: they are created, renamed, and
deleted from the application itself (see routes/categories.py) and stored
in their own table, so the list persists across restarts. Cards reference
a category by its stored name; renaming and deleting a category keeps the
cards in sync inside the same transaction.

All SQL for categories lives here, mirroring cards.py, so migrating from
SQLite to PostgreSQL later means rewriting only this module and cards.py.
"""

import sqlite3
from typing import Any, Optional

import config
from cards import CardValidationError, utcnow_iso


def list_categories(conn: sqlite3.Connection) -> list[dict]:
    """All categories with a live card count, sorted by name."""
    rows = conn.execute(
        """
        SELECT c.id, c.name, COUNT(k.id) AS card_count
        FROM categories c
        LEFT JOIN cards k ON k.category = c.name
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
        raise CardValidationError("name is required and must be a non-empty string.")
    name = name.strip()
    if len(name) > config.CATEGORY_MAX_LENGTH:
        raise CardValidationError(
            f"name must be at most {config.CATEGORY_MAX_LENGTH} characters."
        )
    return name


def _find_by_name(conn: sqlite3.Connection, name: str) -> Optional[str]:
    """Case-insensitive lookup; returns the stored (canonical) name."""
    row = conn.execute(
        "SELECT name FROM categories WHERE name = ?", (name,)
    ).fetchone()
    return row["name"] if row else None


def create_category(conn: sqlite3.Connection, name: Any) -> dict:
    """Create a category. Fails if an equal name (case-insensitive) exists."""
    clean_name = _validate_name(name)
    existing = _find_by_name(conn, clean_name)
    if existing is not None:
        raise CardValidationError(f"A category named {existing!r} already exists.")
    try:
        cursor = conn.execute(
            "INSERT INTO categories (name, created_at) VALUES (?, ?)",
            (clean_name, utcnow_iso()),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        # Lost a race: another request created this name between the check
        # above and the insert (the UNIQUE constraint caught it). Report it
        # as a validation error (400), not a server error (500).
        conn.rollback()
        raise CardValidationError(
            f"A category named {clean_name!r} already exists."
        ) from None
    except sqlite3.Error:
        conn.rollback()
        raise
    return get_category(conn, cursor.lastrowid)


def rename_category(
    conn: sqlite3.Connection, category_id: int, name: Any
) -> Optional[dict]:
    """Rename a category and move every card that used the old name."""
    clean_name = _validate_name(name)
    category = get_category(conn, category_id)
    if category is None:
        return None
    existing = _find_by_name(conn, clean_name)
    if existing is not None and existing != category["name"]:
        raise CardValidationError(f"A category named {existing!r} already exists.")
    try:
        conn.execute("UPDATE categories SET name = ? WHERE id = ?", (clean_name, category_id))
        # Cards store the category name, so follow the rename in the same
        # transaction; no card is left pointing at the old name.
        conn.execute(
            "UPDATE cards SET category = ?, updated_at = ? WHERE category = ?",
            (clean_name, utcnow_iso(), category["name"]),
        )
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
        conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    return True
