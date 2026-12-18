"""Epic repository: larger pieces of work that cards belong to.

An epic has a title, description, color (from the category palette), owner,
optional start/due dates, and a status (open or done). A card links to at
most one epic through cards.epic_id. Any signed-in user can create and edit
epics; deleting one is admin-only and leaves its cards in place, unlinked.
Archiving one, with its cards, is in archive.py.

All SQL for epics lives here, mirroring cards.py and categories.py.
"""

import sqlite3
from datetime import date
from typing import Any, Optional

from homebase import database
from homebase.common.clock import now_local, parse_iso, utcnow_iso
from homebase.common.errors import ValidationError
from homebase.common.validation import (
    check_expected,
    least_used_color,
    validate_color,
    validate_date,
    validate_description,
    validate_owner,
    validate_title,
)
from homebase.features import workflow

STATUSES = ("open", "done")

# ?1 is the Done column. The last card finished (and by whom) gives a finished
# epic its finish time; see _epic.
_SELECT = """
    SELECT e.*, owner.username AS owner_name, creator.username AS creator_name,
           (SELECT COUNT(*) FROM cards c WHERE c.epic_id = e.id AND c.deleted_at IS NULL) AS card_count,
           (SELECT COUNT(*) FROM cards c WHERE c.epic_id = e.id AND c.deleted_at IS NULL
                                               AND c.status = ?1) AS done_count,
           (SELECT MAX(COALESCE(c.completed_at, c.updated_at)) FROM cards c
             WHERE c.epic_id = e.id AND c.deleted_at IS NULL AND c.status = ?1) AS last_done_at,
           (SELECT c.completed_by FROM cards c
             WHERE c.epic_id = e.id AND c.deleted_at IS NULL AND c.status = ?1
             ORDER BY COALESCE(c.completed_at, c.updated_at) DESC, c.id DESC LIMIT 1) AS last_done_by
    FROM epics e
    LEFT JOIN users AS owner ON owner.id = e.owner_id
    LEFT JOIN users AS creator ON creator.id = e.created_by
"""


def _epic(row) -> dict:
    """An epic is finished when it has cards and every one is Done: then
    `finished_at` is when the last one got there, `finished_by` who moved it,
    and `duration_days` the days from its start date (else its creation) to
    then, at least 1. All three are null otherwise."""
    epic = dict(row)
    last_at, last_by = epic.pop("last_done_at"), epic.pop("last_done_by")
    finished = epic["card_count"] > 0 and epic["done_count"] == epic["card_count"]
    epic["finished_at"] = last_at if finished else None
    epic["finished_by"] = last_by if finished else None
    epic["duration_days"] = None
    if finished:
        zone = now_local().tzinfo
        end = parse_iso(last_at).astimezone(zone).date()
        begin = (date.fromisoformat(epic["start_date"]) if epic.get("start_date")
                 else parse_iso(epic["created_at"]).astimezone(zone).date())
        epic["duration_days"] = max(1, (end - begin).days)
    return epic


def list_accomplished(conn: sqlite3.Connection) -> list[dict]:
    """Finished epics, archived ones too, latest first (achievements counts yours)."""
    rows = conn.execute(_SELECT, (workflow.done_status(),)).fetchall()
    finished = [epic for epic in map(_epic, rows) if epic["finished_at"]]
    return sorted(finished, key=lambda epic: (epic["finished_at"], epic["id"]), reverse=True)


def list_epics(conn: sqlite3.Connection) -> list[dict]:
    """Open epics first (by due date, undated last), then done ones. Not the archived ones."""
    rows = conn.execute(
        _SELECT + """
        WHERE e.archived_at IS NULL
        ORDER BY e.status = 'done', e.due_date IS NULL, e.due_date, e.title COLLATE NOCASE
        """,
        (workflow.done_status(),),
    ).fetchall()
    return [_epic(row) for row in rows]


def list_archived(conn: sqlite3.Connection) -> list[dict]:
    """Archived epics, most recently archived first."""
    rows = conn.execute(
        _SELECT + " WHERE e.archived_at IS NOT NULL ORDER BY e.archived_at DESC, e.id DESC",
        (workflow.done_status(),),
    ).fetchall()
    return [_epic(row) for row in rows]


def get_epic(conn: sqlite3.Connection, epic_id: int) -> Optional[dict]:
    row = conn.execute(_SELECT + " WHERE e.id = ?2", (workflow.done_status(), epic_id)).fetchone()
    return _epic(row) if row else None


def _validate_status(status: Any) -> str:
    if status not in STATUSES:
        raise ValidationError("status must be open or done.")
    return status


def _check_dates(start: Optional[str], due: Optional[str]) -> None:
    if start and due and start > due:
        raise ValidationError("start_date must be on or before due_date.")


def _least_used_color(conn: sqlite3.Connection) -> str:
    return least_used_color(row["color"] for row in conn.execute(
        "SELECT color FROM epics WHERE status = 'open' AND archived_at IS NULL"))


def create_epic(conn: sqlite3.Connection, data: dict, created_by: int) -> dict:
    title = validate_title(data.get("title"))
    description = validate_description(data.get("description", ""))
    color = _least_used_color(conn) if data.get("color") is None else validate_color(data["color"])
    status = _validate_status(data.get("status", "open"))
    # Like cards: the owner defaults to the creator; an explicit null leaves it unowned.
    owner = validate_owner(conn, data["owner"]) if "owner" in data else created_by
    start = validate_date(data.get("start_date"), "start_date")
    due = validate_date(data.get("due_date"), "due_date")
    _check_dates(start, due)
    now = utcnow_iso()
    with database.transaction(conn):
        cursor = conn.execute(
            """
            INSERT INTO epics (title, description, color, status, owner_id, start_date, due_date,
                               created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (title, description, color, status, owner, start, due, created_by, now, now),
        )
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
            raise ValidationError("That project is archived; restore it before editing it.")
        check_expected("epic", epic, expected, _COLUMNS)
        title = validate_title(data["title"]) if "title" in data else epic["title"]
        description = validate_description(data["description"]) if "description" in data else epic["description"]
        color = validate_color(data["color"]) if "color" in data else epic["color"]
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
    with database.transaction(conn):
        if conn.execute("SELECT id FROM epics WHERE id = ?", (epic_id,)).fetchone() is None:
            return None
        from homebase.features.achievements import log_completions   # here: achievements imports this module
        log_completions(conn)
        card_ids = [r["id"] for r in conn.execute("SELECT id FROM cards WHERE epic_id = ?", (epic_id,))]
        # updated_at stays, so auto-archive's clock (archive.py) isn't reset.
        conn.execute("UPDATE cards SET epic_id = NULL WHERE epic_id = ?", (epic_id,))
        conn.execute("DELETE FROM epics WHERE id = ?", (epic_id,))
    return card_ids
