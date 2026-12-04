"""Card repository: all card database access and business rules.

The SQL for cards lives here; the other features keep theirs in their own module.
"""

import sqlite3
from typing import Any, Optional

from homebase import config, database
from homebase.common.clock import today_local, utcnow_iso
from homebase.common.errors import ValidationError
from homebase.common.validation import (
    check_expected,
    validate_date,
    validate_description,
    validate_owner,
    validate_title,
)
from homebase.features import workflow


def _start_date_for(status: Optional[str], start_date: Optional[str]) -> Optional[str]:
    """Fill an empty start date when a card goes into the In Progress column.
    A start date that's already set is never changed."""
    if status == workflow.STARTED_STATUS and not start_date:
        return today_local()
    return start_date


# Automation-finding fields (see automation.py), NULL for ordinary cards.
_AUTOMATION_COLUMNS = """af.source AS automation_source, af.fingerprint AS automation_fingerprint,
               af.severity AS automation_severity, af.first_seen AS automation_first_seen,
               af.last_seen AS automation_last_seen, af.missing_since AS automation_missing_since,
               af.reviewed_at AS automation_reviewed_at, af.dismissed_at AS automation_dismissed_at"""


# Who watches each card (see watchers.py), as a list of user ids.
_WATCHER_IDS = "(SELECT GROUP_CONCAT(w.user_id) FROM card_watchers w WHERE w.card_id = cards.id) AS watcher_ids"


def _card(row) -> dict:
    card = dict(row)
    ids = card.get("watcher_ids")
    card["watcher_ids"] = sorted(int(i) for i in str(ids).split(",")) if ids else []
    return card


def list_cards(conn: sqlite3.Connection) -> list[dict]:
    """Cards on the board: not in the trash and not archived."""
    rows = conn.execute(
        f"""
        SELECT cards.*, creator.username AS creator_name, owner.username AS owner_name,
               epic.title AS epic_title,
               (SELECT COUNT(*) FROM card_comments cc WHERE cc.card_id = cards.id) AS comment_count,
               {_WATCHER_IDS},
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
    return [_card(row) for row in rows]


def get_card(conn: sqlite3.Connection, card_id: int, include_deleted: bool = False) -> Optional[dict]:
    """One card; cards in the trash count as missing unless include_deleted."""
    row = conn.execute(
        f"""
        SELECT cards.*, creator.username AS creator_name, owner.username AS owner_name,
               epic.title AS epic_title, epic.archived_at AS epic_archived_at,
               (SELECT COUNT(*) FROM card_comments cc WHERE cc.card_id = cards.id) AS comment_count,
               {_WATCHER_IDS},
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
    return _card(row) if row else None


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


def _validate_priority(priority: Any) -> Optional[str]:
    if priority in (None, ""):
        return None
    if priority not in config.PRIORITIES:
        raise ValidationError(f"priority must be one of: {', '.join(config.PRIORITIES)}.")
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
        raise ValidationError("category must be a string.")
    name = category.strip()
    if not name:
        return None
    row = conn.execute("SELECT name FROM categories WHERE name = ?", (name,)).fetchone()
    if row is None:
        raise ValidationError(
            f"category {category!r} does not exist; create it first (e.g. POST /api/categories)."
        )
    return row["name"]


def _validate_epic(conn: sqlite3.Connection, epic: Any, current: Optional[int] = None) -> Optional[int]:
    """None/empty clears the epic; otherwise an id of an existing epic. An
    archived one is refused, unless the card is already in it (`current`)."""
    if epic in (None, ""):
        return None
    if isinstance(epic, bool) or not isinstance(epic, int):
        raise ValidationError("epic must be an epic id (integer).")
    row = conn.execute("SELECT archived_at FROM epics WHERE id = ?", (epic,)).fetchone()
    if row is None:
        raise ValidationError(f"epic {epic} does not exist.")
    if row["archived_at"] and epic != current:
        raise ValidationError(f"epic {epic} is archived; restore it first.")
    return epic


def _validate_status(status: Any) -> str:
    if not workflow.is_valid_status(status):
        valid = ", ".join(workflow.ordered_statuses())
        raise ValidationError(f"status must be one of: {valid}.")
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
    _unarchive_epic_of(conn, card_id)


def _unarchive_epic_of(conn: sqlite3.Connection, card_id: int) -> None:
    """An archived epic has no cards on the board: if this one is back, so is its epic."""
    conn.execute(
        """
        UPDATE epics SET archived_at = NULL, archived_by = NULL
        WHERE archived_at IS NOT NULL
          AND id = (SELECT epic_id FROM cards
                    WHERE id = ? AND deleted_at IS NULL AND archived_at IS NULL)
        """,
        (card_id,),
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
    clean_title = validate_title(title)
    clean_description = validate_description(description)
    clean_status = _validate_status(status)
    clean_priority = _validate_priority(priority)
    clean_category = _validate_category(conn, category)
    clean_start_date = _start_date_for(clean_status, validate_date(start_date, "start_date"))
    clean_due_date = validate_date(due_date, "due_date")
    clean_owner = validate_owner(conn, owner)
    now = utcnow_iso()

    with database.transaction(conn):
        # Under the write lock, so the epic can't be archived before the card is in it.
        clean_epic = _validate_epic(conn, epic)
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
        if created_by is not None:   # you watch the cards you create
            conn.execute(
                "INSERT INTO card_watchers (card_id, user_id, added_by, created_at) VALUES (?, ?, ?, ?)",
                (cursor.lastrowid, created_by, created_by, now),
            )

    return get_card(conn, cursor.lastrowid)


# API fields a caller can say it saw (see check_expected), and their columns.
_EXPECTED_COLUMNS = {
    "title": "title", "description": "description", "status": "status", "priority": "priority",
    "category": "category", "start_date": "start_date", "due_date": "due_date",
    "owner": "owner_id", "epic": "epic_id",
}


def update_card(conn: sqlite3.Connection, card_id: int, payload: dict) -> Optional[dict]:
    """Update card fields. Only keys present in `payload` are applied.

    Moving between columns is handled by move_card (PATCH); if `status`
    changes here, the card is appended to the end of the new column. The
    field update and the column move commit together or not at all.

    `payload["expected"]` may hold the old values the caller saw, by field. If
    one has changed since, nothing is saved and ConflictError is raised.
    """
    if get_card(conn, card_id) is None:
        return None   # nothing to write, so don't wait for the write lock
    with database.transaction(conn):
        # Read under the write lock, so fields that aren't in the payload can't
        # be put back to values another request has just replaced.
        card = get_card(conn, card_id)
        if card is None:
            return None
        check_expected("card", card, payload.get("expected"), _EXPECTED_COLUMNS)

        if "title" not in payload:
            payload = {"title": card["title"], **payload}

        new_title = validate_title(payload["title"])
        new_description = (
            validate_description(payload["description"])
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
            validate_date(payload["start_date"], "start_date") if "start_date" in payload else card["start_date"]
        )
        new_due_date = (
            validate_date(payload["due_date"], "due_date") if "due_date" in payload else card["due_date"]
        )
        new_status = (
            _validate_status(payload["status"]) if "status" in payload else None
        )
        new_owner = (
            validate_owner(conn, payload["owner"]) if "owner" in payload else card["owner_id"]
        )
        new_epic = (
            _validate_epic(conn, payload["epic"], card["epic_id"]) if "epic" in payload else card["epic_id"]
        )

        current_status = card["status"]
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
        raise ValidationError("position must be a non-negative integer.")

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
        _unarchive_epic_of(conn, card_id)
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
