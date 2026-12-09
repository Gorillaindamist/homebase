"""Epic repository: larger pieces of work that cards belong to.

An epic has a title, description, color (from the category palette), owner,
optional start/due dates, and a status (open or done). A card links to at
most one epic through cards.epic_id. Any signed-in user can create and edit
epics; deleting one is admin-only and leaves its cards in place, unlinked.
Archiving one, with its cards, is in archive.py.

All SQL for epics lives here, mirroring cards.py and categories.py.
"""

import sqlite3
from typing import Any, Optional

from homebase import config, database
from homebase.common.clock import utcnow_iso
from homebase.common.errors import ValidationError
from homebase.common.validation import (
    check_expected,
    validate_date,
    validate_description,
    validate_owner,
    validate_title,
)
from homebase.features import workflow

STATUSES = ("open", "done")

_SELECT = """
    SELECT e.*, owner.username AS owner_name, creator.username AS creator_name,
           (SELECT COUNT(*) FROM cards c WHERE c.epic_id = e.id AND c.deleted_at IS NULL) AS card_count,
           (SELECT COUNT(*) FROM cards c WHERE c.epic_id = e.id AND c.deleted_at IS NULL
                                               AND c.status = ?) AS done_count
    FROM epics e
    LEFT JOIN users AS owner ON owner.id = e.owner_id
    LEFT JOIN users AS creator ON creator.id = e.created_by
"""


def list_epics(conn: sqlite3.Connection) -> list[dict]:
    """Open epics first (by due date, undated last), then done ones. Not the archived ones."""
    rows = conn.execute(
        _SELECT + """
        WHERE e.archived_at IS NULL
        ORDER BY e.status = 'done', e.due_date IS NULL, e.due_date, e.title COLLATE NOCASE
        """,
        (workflow.done_status(),),
    ).fetchall()
    return [dict(row) for row in rows]


def list_archived(conn: sqlite3.Connection) -> list[dict]:
    """Archived epics, most recently archived first."""
    rows = conn.execute(
        _SELECT + " WHERE e.archived_at IS NOT NULL ORDER BY e.archived_at DESC, e.id DESC",
        (workflow.done_status(),),
    ).fetchall()
    return [dict(row) for row in rows]


def get_epic(conn: sqlite3.Connection, epic_id: int) -> Optional[dict]:
    row = conn.execute(_SELECT + " WHERE e.id = ?", (workflow.done_status(), epic_id)).fetchone()
    return dict(row) if row else None


def _validate_color(color: Any) -> str:
    if color not in config.CATEGORY_COLORS:
        raise ValidationError("color must be one of: " + ", ".join(config.CATEGORY_COLORS) + ".")
    return color


def _validate_status(status: Any) -> str:
    if status not in STATUSES:
        raise ValidationError("status must be open or done.")
    return status


def _check_dates(start: Optional[str], due: Optional[str]) -> None:
    if start and due and start > due:
        raise ValidationError("start_date must be on or before due_date.")


def _least_used_color(conn: sqlite3.Connection) -> str:
    counts = {color: 0 for color in config.CATEGORY_COLORS}
    for row in conn.execute("SELECT color FROM epics WHERE status = 'open' AND archived_at IS NULL"):
        if row["color"] in counts:
            counts[row["color"]] += 1
    return min(config.CATEGORY_COLORS, key=lambda color: counts[color])


def create_epic(conn: sqlite3.Connection, data: dict, created_by: int) -> dict:
    title = validate_title(data.get("title"))
    description = validate_description(data.get("description", ""))
    color = _least_used_color(conn) if data.get("color") is None else _validate_color(data["color"])
    status = _validate_status(data.get("status", "open"))
    # Like cards: the owner defaults to the creator; an explicit null leaves it unowned.
    owner = validate_owner(conn, data["owner"]) if "owner" in data else created_by
    start = validate_date(data.get("start_date"), "start_date")
    due = validate_date(data.get("due_date"), "due_date")
    _check_dates(start, due)
    now = utcnow_iso()
    cursor = conn.execute(
        """
        INSERT INTO epics (title, description, color, status, owner_id, start_date, due_date,
                           created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (title, description, color, status, owner, start, due, created_by, now, now),
    )
    conn.commit()
    return get_epic(conn, cursor.lastrowid)


# API fields that can be edited, and their columns.
_COLUMNS = {
    "title": "title", "description": "description", "color": "color", "status": "status",
    "owner": "owner_id", "start_date": "start_date", "due_date": "due_date",
}


def update_epic(conn: sqlite3.Connection, epic_id: int, data: dict) -> Optional[dict]:
    """Apply only the fields present in `data`, unless `data["expected"]` is out of date."""
    data = dict(data)
    expected = data.pop("expected", None)
    if get_epic(conn, epic_id) is None:
        return None   # nothing to write, so don't wait for the write lock
    if not data or set(data) - set(_COLUMNS):
        raise ValidationError("Provide any of: " + ", ".join(sorted(_COLUMNS)) + ".")
    with database.transaction(conn):
        # Read under the write lock, like cards.update_card.
        epic = get_epic(conn, epic_id)
        if epic is None:
            return None
        if epic["archived_at"]:
            raise ValidationError("That epic is archived; restore it before editing it.")
        check_expected("epic", epic, expected, _COLUMNS)
        title = validate_title(data["title"]) if "title" in data else epic["title"]
        description = validate_description(data["description"]) if "description" in data else epic["description"]
        color = _validate_color(data["color"]) if "color" in data else epic["color"]
        status = _validate_status(data["status"]) if "status" in data else epic["status"]
        owner = validate_owner(conn, data["owner"]) if "owner" in data else epic["owner_id"]
        start = validate_date(data["start_date"], "start_date") if "start_date" in data else epic["start_date"]
        due = validate_date(data["due_date"], "due_date") if "due_date" in data else epic["due_date"]
        _check_dates(start, due)
        conn.execute(
            """
            UPDATE epics SET title = ?, description = ?, color = ?, status = ?, owner_id = ?,
                             start_date = ?, due_date = ?, updated_at = ?
            WHERE id = ?
            """,
            (title, description, color, status, owner, start, due, utcnow_iso(), epic_id),
        )
    return get_epic(conn, epic_id)


def delete_epic(conn: sqlite3.Connection, epic_id: int) -> Optional[list[int]]:
    """Delete an epic and unlink its cards. Returns the unlinked card ids, or None if not found."""
    try:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT id FROM epics WHERE id = ?", (epic_id,)).fetchone() is None:
            conn.rollback()
            return None
        card_ids = [r["id"] for r in conn.execute("SELECT id FROM cards WHERE epic_id = ?", (epic_id,))]
        # updated_at stays, so auto-archive's clock (archive.py) isn't reset.
        conn.execute("UPDATE cards SET epic_id = NULL WHERE epic_id = ?", (epic_id,))
        conn.execute("DELETE FROM epics WHERE id = ?", (epic_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return card_ids
