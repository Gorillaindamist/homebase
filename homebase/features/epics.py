"""Epic repository: larger pieces of work that cards belong to.

An epic has a title, description, color (from the category palette), owner,
optional start/due dates, and a status (open or done). A card links to at
most one epic through cards.epic_id. Any signed-in user can create and edit
epics; deleting one is admin-only and leaves its cards in place, unlinked.

All SQL for epics lives here, mirroring cards.py and categories.py.
"""

import sqlite3
from typing import Any, Optional

from homebase import config
from homebase.features import workflow
from homebase.features.cards import (
    CardValidationError,
    _validate_description,
    _validate_due_date,
    _validate_owner,
    _validate_start_date,
    _validate_title,
    utcnow_iso,
)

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


def _done_status() -> str:
    """The last workflow column counts as done for an epic's progress."""
    return workflow.ordered_statuses()[-1]


def list_epics(conn: sqlite3.Connection) -> list[dict]:
    """Open epics first (by due date, undated last), then done ones."""
    rows = conn.execute(
        _SELECT + """
        ORDER BY e.status = 'done', e.due_date IS NULL, e.due_date, e.title COLLATE NOCASE
        """,
        (_done_status(),),
    ).fetchall()
    return [dict(row) for row in rows]


def get_epic(conn: sqlite3.Connection, epic_id: int) -> Optional[dict]:
    row = conn.execute(_SELECT + " WHERE e.id = ?", (_done_status(), epic_id)).fetchone()
    return dict(row) if row else None


def _validate_color(color: Any) -> str:
    if color not in config.CATEGORY_COLORS:
        raise CardValidationError("color must be one of: " + ", ".join(config.CATEGORY_COLORS) + ".")
    return color


def _validate_status(status: Any) -> str:
    if status not in STATUSES:
        raise CardValidationError("status must be open or done.")
    return status


def _check_dates(start: Optional[str], due: Optional[str]) -> None:
    if start and due and start > due:
        raise CardValidationError("start_date must be on or before due_date.")


def _least_used_color(conn: sqlite3.Connection) -> str:
    counts = {color: 0 for color in config.CATEGORY_COLORS}
    for row in conn.execute("SELECT color FROM epics WHERE status = 'open'"):
        if row["color"] in counts:
            counts[row["color"]] += 1
    return min(config.CATEGORY_COLORS, key=lambda color: counts[color])


def create_epic(conn: sqlite3.Connection, data: dict, created_by: int) -> dict:
    title = _validate_title(data.get("title"))
    description = _validate_description(data.get("description", ""))
    color = _least_used_color(conn) if data.get("color") is None else _validate_color(data["color"])
    status = _validate_status(data.get("status", "open"))
    # Like cards: the owner defaults to the creator; an explicit null leaves it unowned.
    owner = _validate_owner(conn, data["owner"]) if "owner" in data else created_by
    start = _validate_start_date(data.get("start_date"))
    due = _validate_due_date(data.get("due_date"))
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


def update_epic(conn: sqlite3.Connection, epic_id: int, data: dict) -> Optional[dict]:
    """Apply only the fields present in `data`."""
    epic = get_epic(conn, epic_id)
    if epic is None:
        return None
    allowed = {"title", "description", "color", "status", "owner", "start_date", "due_date"}
    if not data or set(data) - allowed:
        raise CardValidationError("Provide any of: " + ", ".join(sorted(allowed)) + ".")
    title = _validate_title(data["title"]) if "title" in data else epic["title"]
    description = _validate_description(data["description"]) if "description" in data else epic["description"]
    color = _validate_color(data["color"]) if "color" in data else epic["color"]
    status = _validate_status(data["status"]) if "status" in data else epic["status"]
    owner = _validate_owner(conn, data["owner"]) if "owner" in data else epic["owner_id"]
    start = _validate_start_date(data["start_date"]) if "start_date" in data else epic["start_date"]
    due = _validate_due_date(data["due_date"]) if "due_date" in data else epic["due_date"]
    _check_dates(start, due)
    conn.execute(
        """
        UPDATE epics SET title = ?, description = ?, color = ?, status = ?, owner_id = ?,
                         start_date = ?, due_date = ?, updated_at = ?
        WHERE id = ?
        """,
        (title, description, color, status, owner, start, due, utcnow_iso(), epic_id),
    )
    conn.commit()
    return get_epic(conn, epic_id)


def delete_epic(conn: sqlite3.Connection, epic_id: int) -> Optional[list[int]]:
    """Delete an epic and unlink its cards. Returns the unlinked card ids, or None if not found."""
    try:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT id FROM epics WHERE id = ?", (epic_id,)).fetchone() is None:
            conn.rollback()
            return None
        card_ids = [r["id"] for r in conn.execute("SELECT id FROM cards WHERE epic_id = ?", (epic_id,))]
        conn.execute("UPDATE cards SET epic_id = NULL, updated_at = ? WHERE epic_id = ?",
                     (utcnow_iso(), epic_id))
        conn.execute("DELETE FROM epics WHERE id = ?", (epic_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return card_ids
