"""Card repository: all card database access and business rules.

Every SQL query in the project lives here (or in categories.py, for the
user-defined category registry), so migrating from SQLite to PostgreSQL
later means rewriting only these modules.
"""

import sqlite3
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Any, Optional

import config
import workflow


class CardValidationError(Exception):
    """Card data failed validation; the API layer renders this as HTTP 400."""


def today_local() -> str:
    """Today's date (YYYY-MM-DD) in config.TIMEZONE, falling back to UTC."""
    try:
        zone = ZoneInfo(config.TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        zone = timezone.utc
    return datetime.now(zone).date().isoformat()


def _start_date_for(status: Optional[str], start_date: Optional[str]) -> Optional[str]:
    """Fill an empty start date when a card goes into the In Progress column.
    A start date that's already set is never changed."""
    if status == workflow.STARTED_STATUS and not start_date:
        return today_local()
    return start_date


def utcnow_iso() -> str:
    """Current UTC time as ISO-8601 (portable between SQLite and Postgres)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# Automation-finding fields (see automation.py), NULL for ordinary cards.
_AUTOMATION_COLUMNS = """af.source AS automation_source, af.fingerprint AS automation_fingerprint,
               af.severity AS automation_severity, af.first_seen AS automation_first_seen,
               af.last_seen AS automation_last_seen, af.missing_since AS automation_missing_since,
               af.reviewed_at AS automation_reviewed_at, af.dismissed_at AS automation_dismissed_at"""


def list_cards(conn: sqlite3.Connection) -> list[dict]:
    """Cards on the board: not in the trash and not archived."""
    rows = conn.execute(
        f"""
        SELECT cards.*, creator.username AS creator_name, owner.username AS owner_name,
               epic.title AS epic_title,
               (SELECT COUNT(*) FROM card_comments cc WHERE cc.card_id = cards.id) AS comment_count,
               {_AUTOMATION_COLUMNS}
        FROM cards
        LEFT JOIN users AS creator ON creator.id = cards.created_by
        LEFT JOIN users AS owner ON owner.id = cards.owner_id
        LEFT JOIN epics AS epic ON epic.id = cards.epic_id
        LEFT JOIN automation_findings AS af ON af.card_id = cards.id
        WHERE cards.deleted_at IS NULL AND cards.archived_at IS NULL
        ORDER BY cards.position, cards.id
        """
    ).fetchall()
    return [dict(row) for row in rows]


def get_card(conn: sqlite3.Connection, card_id: int, include_deleted: bool = False) -> Optional[dict]:
    """One card; cards in the trash count as missing unless include_deleted."""
    row = conn.execute(
        f"""
        SELECT cards.*, creator.username AS creator_name, owner.username AS owner_name,
               epic.title AS epic_title,
               (SELECT COUNT(*) FROM card_comments cc WHERE cc.card_id = cards.id) AS comment_count,
               {_AUTOMATION_COLUMNS}
        FROM cards
        LEFT JOIN users AS creator ON creator.id = cards.created_by
        LEFT JOIN users AS owner ON owner.id = cards.owner_id
        LEFT JOIN epics AS epic ON epic.id = cards.epic_id
        LEFT JOIN automation_findings AS af ON af.card_id = cards.id
        WHERE cards.id = ? AND (? OR cards.deleted_at IS NULL)
        """,
        (card_id, int(include_deleted)),
    ).fetchone()
    return dict(row) if row else None


def _column_ids(conn: sqlite3.Connection, status: str) -> list[int]:
    rows = conn.execute(
        "SELECT id FROM cards WHERE status = ? AND deleted_at IS NULL AND archived_at IS NULL "
        "ORDER BY position, id",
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


def _validate_epic(conn: sqlite3.Connection, epic: Any) -> Optional[int]:
    """None/empty clears the epic; otherwise an id of an existing epic."""
    if epic in (None, ""):
        return None
    if isinstance(epic, bool) or not isinstance(epic, int):
        raise CardValidationError("epic must be an epic id (integer).")
    if conn.execute("SELECT id FROM epics WHERE id = ?", (epic,)).fetchone() is None:
        raise CardValidationError(f"epic {epic} does not exist.")
    return epic


def _validate_status(status: Any) -> str:
    if not workflow.is_valid_status(status):
        valid = ", ".join(workflow.ordered_statuses())
        raise CardValidationError(f"status must be one of: {valid}.")
    return status


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------
#
# Every write runs in a single BEGIN IMMEDIATE transaction. IMMEDIATE takes
# the database write lock up front, so reads that decide positions (column
# length, current order) cannot be invalidated by another gunicorn worker
# before this transaction commits.

def _begin(conn: sqlite3.Connection) -> None:
    conn.execute("BEGIN IMMEDIATE")


def _current_status(conn: sqlite3.Connection, card_id: int) -> Optional[str]:
    row = conn.execute(
        "SELECT status FROM cards WHERE id = ? AND deleted_at IS NULL", (card_id,)
    ).fetchone()
    return row["status"] if row else None


def _unarchive(conn: sqlite3.Connection, card_id: int) -> None:
    """Take a card out of the archive (no commit; positions are set by the caller)."""
    conn.execute(
        "UPDATE cards SET archived_at = NULL, archived_by = NULL WHERE id = ?", (card_id,)
    )


def _place(
    conn: sqlite3.Connection,
    card_id: int,
    from_status: str,
    to_status: str,
    position: int,
) -> None:
    """Put a card at `position` in `to_status` and renumber affected columns.

    Source and target columns are renumbered densely (0..n). Does not commit:
    callers run it inside their own transaction.
    """
    for column_status in sorted({from_status, to_status}):
        ids = [cid for cid in _column_ids(conn, column_status) if cid != card_id]
        if column_status == to_status:
            ids.insert(max(0, min(position, len(ids))), card_id)
        for index, cid in enumerate(ids):
            conn.execute("UPDATE cards SET position = ? WHERE id = ?", (index, cid))
    conn.execute(
        "UPDATE cards SET status = ?, updated_at = ? WHERE id = ?",
        (to_status, utcnow_iso(), card_id),
    )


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
    epic: Optional[int] = None,
) -> dict:
    clean_title = _validate_title(title)
    clean_description = _validate_description(description)
    clean_status = _validate_status(status)
    clean_priority = _validate_priority(priority)
    clean_category = _validate_category(conn, category)
    clean_start_date = _start_date_for(clean_status, _validate_start_date(start_date))
    clean_due_date = _validate_due_date(due_date)
    clean_owner = _validate_owner(conn, owner)
    clean_epic = _validate_epic(conn, epic)
    now = utcnow_iso()

    try:
        _begin(conn)
        # Read the append position under the write lock, so two cards created
        # at the same moment cannot be given the same position.
        position = _next_position(conn, clean_status)
        cursor = conn.execute(
            """
            INSERT INTO cards
                (title, description, status, position, priority, category,
                 start_date, due_date, created_at, updated_at, created_by, owner_id, epic_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                clean_epic,
            ),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return get_card(conn, cursor.lastrowid)


def update_card(conn: sqlite3.Connection, card_id: int, payload: dict) -> Optional[dict]:
    """Update card fields. Only keys present in `payload` are applied.

    Moving between columns is handled by move_card (PATCH); if `status`
    changes here, the card is appended to the end of the new column. The
    field update and the column move commit together or not at all.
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
        _validate_status(payload["status"]) if "status" in payload else None
    )
    new_owner = (
        _validate_owner(conn, payload["owner"]) if "owner" in payload else card["owner_id"]
    )
    new_epic = (
        _validate_epic(conn, payload["epic"]) if "epic" in payload else card["epic_id"]
    )

    try:
        _begin(conn)
        # Re-read the status under the write lock: another request may have
        # moved (or deleted) the card since it was read above.
        current_status = _current_status(conn, card_id)
        if current_status is None:
            conn.rollback()
            return None
        if new_status is not None and new_status != current_status:
            new_start_date = _start_date_for(new_status, new_start_date)
        conn.execute(
            """
            UPDATE cards
            SET title = ?, description = ?, priority = ?, category = ?,
                start_date = ?, due_date = ?, owner_id = ?, epic_id = ?, updated_at = ?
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
                new_epic,
                utcnow_iso(),
                card_id,
            ),
        )
        if new_status is not None and new_status != current_status:
            _unarchive(conn, card_id)
            # The card is not in the new column yet, so the column length is
            # the append index.
            _place(conn, card_id, current_status, new_status, _next_position(conn, new_status))
        conn.commit()
    except Exception:
        conn.rollback()
        raise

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
    clean_status = None if status is None else _validate_status(status)
    if isinstance(position, bool) or not isinstance(position, int) or position < 0:
        raise CardValidationError("position must be a non-negative integer.")

    try:
        _begin(conn)
        current_status = _current_status(conn, card_id)
        if current_status is None:
            conn.rollback()
            return None
        # Moving an archived card (e.g. from the Archive view) puts it back on the board.
        _unarchive(conn, card_id)
        if clean_status == workflow.STARTED_STATUS and current_status != clean_status:
            conn.execute(
                "UPDATE cards SET start_date = ? WHERE id = ? AND (start_date IS NULL OR start_date = '')",
                (today_local(), card_id),
            )
        _place(conn, card_id, current_status, clean_status or current_status, position)
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return get_card(conn, card_id)


def trash_card(conn: sqlite3.Connection, card_id: int, user_id: Optional[int]) -> bool:
    """Move a card to the trash and renumber its column. Returns False if not found.

    The row, its comments and its epic link stay, so restore_card can bring
    it back; purge_card removes it for good.
    """
    try:
        _begin(conn)
        status = _current_status(conn, card_id)
        if status is None:
            conn.rollback()
            return False
        conn.execute(
            "UPDATE cards SET deleted_at = ?, deleted_by = ? WHERE id = ?",
            (utcnow_iso(), user_id, card_id),
        )
        for index, cid in enumerate(_column_ids(conn, status)):
            conn.execute("UPDATE cards SET position = ? WHERE id = ?", (index, cid))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return True


def list_trash(conn: sqlite3.Connection) -> list[dict]:
    """Cards in the trash, most recently deleted first."""
    rows = conn.execute(
        """
        SELECT cards.*, creator.username AS creator_name, owner.username AS owner_name,
               deleter.username AS deleted_by_name, epic.title AS epic_title,
               (SELECT COUNT(*) FROM card_comments cc WHERE cc.card_id = cards.id) AS comment_count
        FROM cards
        LEFT JOIN users AS creator ON creator.id = cards.created_by
        LEFT JOIN users AS owner ON owner.id = cards.owner_id
        LEFT JOIN users AS deleter ON deleter.id = cards.deleted_by
        LEFT JOIN epics AS epic ON epic.id = cards.epic_id
        WHERE cards.deleted_at IS NOT NULL
        ORDER BY cards.deleted_at DESC, cards.id DESC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def restore_card(conn: sqlite3.Connection, card_id: int) -> Optional[dict]:
    """Take a card out of the trash, at the end of its column. None if not in the trash."""
    try:
        _begin(conn)
        row = conn.execute(
            "SELECT status FROM cards WHERE id = ? AND deleted_at IS NOT NULL", (card_id,)
        ).fetchone()
        if row is None:
            conn.rollback()
            return None
        conn.execute(
            "UPDATE cards SET deleted_at = NULL, deleted_by = NULL, position = ?, updated_at = ? WHERE id = ?",
            (_next_position(conn, row["status"]), utcnow_iso(), card_id),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return get_card(conn, card_id)


def purge_card(conn: sqlite3.Connection, card_id: int) -> bool:
    """Delete a trashed card for good (its comments and notifications go with it)."""
    cursor = conn.execute(
        "DELETE FROM cards WHERE id = ? AND deleted_at IS NOT NULL", (card_id,)
    )
    conn.commit()
    return cursor.rowcount > 0
