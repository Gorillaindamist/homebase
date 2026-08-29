"""Card repository: all card database access and business rules.

Every SQL query in the project lives here, so migrating from SQLite to
PostgreSQL later means rewriting only this module.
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
    rows = conn.execute("SELECT * FROM cards ORDER BY position, id").fetchall()
    return [dict(row) for row in rows]


def get_card(conn: sqlite3.Connection, card_id: int) -> Optional[dict]:
    row = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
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
    priority: Any = None,
    start_date: Any = None,
    due_date: Any = None,
) -> dict:
    """Create a card in the default (To Do) column, appended at the end."""
    clean_title = _validate_title(title)
    clean_description = _validate_description(description)
    clean_priority = _validate_priority(priority)
    clean_start_date = _validate_start_date(start_date)
    clean_due_date = _validate_due_date(due_date)

    now = utcnow_iso()
    cursor = conn.execute(
        """
        INSERT INTO cards (title, description, status, position, priority, start_date,
                           due_date, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            clean_title,
            clean_description,
            workflow.DEFAULT_STATUS,
            _next_position(conn, workflow.DEFAULT_STATUS),
            clean_priority,
            clean_start_date,
            clean_due_date,
            now,
            now,
        ),
    )
    conn.commit()
    return get_card(conn, cursor.lastrowid)


def update_card(conn: sqlite3.Connection, card_id: int, payload: Any) -> Optional[dict]:
    """Update editable fields. `title` is required; omitted fields keep their
    current value. Changing `status` moves the card to the end of the new
    column. Returns the updated card, or None if the card does not exist.
    """
    if not isinstance(payload, dict):
        raise CardValidationError("Request body must be a JSON object.")
    if "title" not in payload:
        raise CardValidationError("title is required.")

    card = get_card(conn, card_id)
    if card is None:
        return None

    new_title = _validate_title(payload["title"])
    new_description = _validate_description(payload.get("description", card["description"]))
    new_priority = (
        _validate_priority(payload["priority"]) if "priority" in payload else card["priority"]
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

    try:
        conn.execute(
            """
            UPDATE cards
            SET title = ?, description = ?, priority = ?, start_date = ?, due_date = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                new_title,
                new_description,
                new_priority,
                new_start_date,
                new_due_date,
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
