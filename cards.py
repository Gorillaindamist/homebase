"""Card repository: all card database access and business rules.

Every SQL query in the project lives here (or in categories.py, for the
user-defined category registry), so migrating from SQLite to PostgreSQL
later means rewriting only these modules.
"""

import sqlite3
from datetime import date, datetime, timezone
from typing import Any, Optional

import config
import workflow


class CardValidationError(Exception):
    """Card data failed validation; the API layer renders this as HTTP 400."""


def utcnow_iso() -> str:
    """Current UTC time as ISO-8601 (portable between SQLite and Postgres)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def list_cards(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT cards.*, creator.username AS creator_name, owner.username AS owner_name
        FROM cards
        LEFT JOIN users AS creator ON creator.id = cards.created_by
        LEFT JOIN users AS owner ON owner.id = cards.owner_id
        ORDER BY cards.position, cards.id
        """
    ).fetchall()
    return [dict(row) for row in rows]


def get_card(conn: sqlite3.Connection, card_id: int) -> Optional[dict]:
    row = conn.execute(
        """
        SELECT cards.*, creator.username AS creator_name, owner.username AS owner_name
        FROM cards
        LEFT JOIN users AS creator ON creator.id = cards.created_by
        LEFT JOIN users AS owner ON owner.id = cards.owner_id
        WHERE cards.id = ?
        """,
        (card_id,),
    ).fetchone()
    return dict(row) if row else None


def _column_ids(conn: sqlite3.Connection, status: str) -> list[int]:
    rows = conn.execute(
        "SELECT id FROM cards WHERE status = ? ORDER BY position, id",
        (status,),
    ).fetchall()
    return [row["id"] for row in rows]


def _next_position(conn: sqlite3.Connection, status: str) -> int:
    return len(_column_ids(conn, status))


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_title(title: Any) -> str:
    if not isinstance(title, str) or not title.strip():
        raise CardValidationError("title is required and must be a non-empty string.")
    title = title.strip()
    if len(title) > config.TITLE_MAX_LENGTH:
        raise CardValidationError(f"title must be at most {config.TITLE_MAX_LENGTH} characters.")
    return title


def _validate_description(description: Any) -> str:
    if description is None:
        return ""
    if not isinstance(description, str):
        raise CardValidationError("description must be a string.")
    description = description.strip()
    if len(description) > config.DESCRIPTION_MAX_LENGTH:
        raise CardValidationError(
            f"description must be at most {config.DESCRIPTION_MAX_LENGTH} characters."
        )
    return description


def _validate_priority(priority: Any) -> Optional[str]:
    if priority in (None, ""):
        return None
    if priority not in config.PRIORITIES:
        raise CardValidationError(f"priority must be one of: {', '.join(config.PRIORITIES)}.")
    return priority


def _validate_category(conn: sqlite3.Connection, category: Any) -> Optional[str]:
    """Resolve the card's category against the user-defined categories table.

    Categories are created from the application itself (see categories.py);
    a card may only reference one of the names that already exists. Returns
    the canonical stored name so lookups stay case-insensitive.
    """
    if category in (None, ""):
        return None
    if not isinstance(category, str):
        raise CardValidationError("category must be a string.")
    name = category.strip()
    if not name:
        return None
    row = conn.execute("SELECT name FROM categories WHERE name = ?", (name,)).fetchone()
    if row is None:
        raise CardValidationError(
            f"category {category!r} does not exist; create it first (e.g. POST /api/categories)."
        )
    return row["name"]


def _validate_due_date(due_date: Any) -> Optional[str]:
    if due_date in (None, ""):
        return None
    if not isinstance(due_date, str):
        raise CardValidationError("due_date must be a YYYY-MM-DD date string.")
    try:
        return date.fromisoformat(due_date.strip()).isoformat()
    except ValueError as exc:
        raise CardValidationError("due_date must be a valid YYYY-MM-DD date.") from exc


def _validate_start_date(start_date: Any) -> Optional[str]:
    if start_date in (None, ""):
        return None
    if not isinstance(start_date, str):
        raise CardValidationError("start_date must be a YYYY-MM-DD date string.")
    try:
        return date.fromisoformat(start_date.strip()).isoformat()
    except ValueError as exc:
        raise CardValidationError("start_date must be a valid YYYY-MM-DD date.") from exc


def _validate_owner(conn: sqlite3.Connection, owner: Any) -> Optional[int]:
    """Resolve the card's owner against the users table.

    None/empty clears ownership; any other value must be an id of an
    existing user (deactivated users may still own cards).
    """
    if owner in (None, ""):
        return None
    if isinstance(owner, bool) or not isinstance(owner, int):
        raise CardValidationError("owner must be a user id (integer).")
    if conn.execute("SELECT id FROM users WHERE id = ?", (owner,)).fetchone() is None:
        raise CardValidationError(f"owner {owner} does not exist.")
    return owner


def _validate_status(status: Any) -> str:
    if not workflow.is_valid_status(status):
        valid = ", ".join(workflow.ordered_statuses())
        raise CardValidationError(f"status must be one of: {valid}.")
    return status


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

def create_card(
    conn: sqlite3.Connection,
    title: Any,
    description: Any = "",
    status: Any = workflow.DEFAULT_STATUS,
    priority: Any = None,
    category: Any = None,
    start_date: Any = None,
    due_date: Any = None,
    created_by: Optional[int] = None,
    owner: Optional[int] = None,
) -> dict:
    clean_title = _validate_title(title)
    clean_description = _validate_description(description)
    clean_status = _validate_status(status)
    clean_priority = _validate_priority(priority)
    clean_category = _validate_category(conn, category)
    clean_start_date = _validate_start_date(start_date)
    clean_due_date = _validate_due_date(due_date)
    clean_owner = _validate_owner(conn, owner)
    now = utcnow_iso()
    position = _next_position(conn, clean_status)

    try:
        cursor = conn.execute(
            """
            INSERT INTO cards
                (title, description, status, position, priority, category,
                 start_date, due_date, created_at, updated_at, created_by, owner_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_title,
                clean_description,
                clean_status,
                position,
                clean_priority,
                clean_category,
                clean_start_date,
                clean_due_date,
                now,
                now,
                created_by,
                clean_owner,
            ),
        )
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise

    return get_card(conn, cursor.lastrowid)


def update_card(conn: sqlite3.Connection, card_id: int, payload: dict) -> Optional[dict]:
    """Update card fields. Only keys present in `payload` are applied.

    Moving between columns is handled by move_card (PATCH); if `status`
    changes here, the card is appended to the end of the new column.
    """
    card = get_card(conn, card_id)
    if card is None:
        return None

    if "title" not in payload:
        payload = {"title": card["title"], **payload}

    new_title = _validate_title(payload["title"])
    new_description = (
        _validate_description(payload["description"])
        if "description" in payload
        else card["description"]
    )
    new_priority = (
        _validate_priority(payload["priority"]) if "priority" in payload else card["priority"]
    )
    new_category = (
        _validate_category(conn, payload["category"])
        if "category" in payload
        else card["category"]
    )
    new_start_date = (
        _validate_start_date(payload["start_date"]) if "start_date" in payload else card["start_date"]
    )
    new_due_date = (
        _validate_due_date(payload["due_date"]) if "due_date" in payload else card["due_date"]
    )
    new_status = (
        _validate_status(payload["status"]) if "status" in payload else card["status"]
    )
    new_owner = (
        _validate_owner(conn, payload["owner"]) if "owner" in payload else card["owner_id"]
    )

    try:
        conn.execute(
            """
            UPDATE cards
            SET title = ?, description = ?, priority = ?, category = ?,
                start_date = ?, due_date = ?, owner_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_title,
                new_description,
                new_priority,
                new_category,
                new_start_date,
                new_due_date,
                new_owner,
                utcnow_iso(),
                card_id,
            ),
        )
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise

    if new_status != card["status"]:
        # The card is not in the new column yet, so the column length is the
        # append index; move_card renumbers both columns in one transaction.
        move_card(conn, card_id, new_status, _next_position(conn, new_status))

    return get_card(conn, card_id)


def move_card(
    conn: sqlite3.Connection,
    card_id: int,
    status: Any,
    position: Any,
) -> Optional[dict]:
    """Move a card to `position` (0-based index) in column `status`.

    `status` may be None to reorder within the card's current column.
    Source and target columns are renumbered densely (0..n) inside a single
    transaction, so ordering survives refreshes and application restarts.
    """
    card = get_card(conn, card_id)
    if card is None:
        return None

    if status is None:
        status = card["status"]
    clean_status = _validate_status(status)
    if isinstance(position, bool) or not isinstance(position, int) or position < 0:
        raise CardValidationError("position must be a non-negative integer.")

    affected_columns = sorted({card["status"], clean_status})

    new_orders = {}
    for column_status in affected_columns:
        ids = [cid for cid in _column_ids(conn, column_status) if cid != card_id]
        if column_status == clean_status:
            ids.insert(max(0, min(position, len(ids))), card_id)
        new_orders[column_status] = ids

    try:
        for column_status, ids in new_orders.items():
            for index, cid in enumerate(ids):
                conn.execute("UPDATE cards SET position = ? WHERE id = ?", (index, cid))
        conn.execute(
            "UPDATE cards SET status = ?, updated_at = ? WHERE id = ?",
            (clean_status, utcnow_iso(), card_id),
        )
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise

    return get_card(conn, card_id)


def delete_card(conn: sqlite3.Connection, card_id: int) -> bool:
    """Delete a card and renumber its column. Returns False if not found."""
    card = get_card(conn, card_id)
    if card is None:
        return False

    try:
        conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
        ids = _column_ids(conn, card["status"])
        for index, cid in enumerate(ids):
            conn.execute("UPDATE cards SET position = ? WHERE id = ?", (index, cid))
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    return True
