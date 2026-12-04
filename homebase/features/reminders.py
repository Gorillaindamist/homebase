"""Reminders: private dated notes, and bell notices for things coming due.

Each user sees and changes only their own reminders; every query here is scoped
by user_id. due_notices() runs when the bell asks for news, so reminders need
no background job:

- a personal reminder notifies once on its date (notified_at records that, so
  pruning old notifications never brings it back);
- a card you own that isn't done notifies once when its due date is tomorrow,
  today or up to DUE_LOOKBACK_DAYS past. Moving the due date re-arms it.
"""

import sqlite3
from datetime import date, timedelta
from typing import Any, Optional

from homebase import database
from homebase.common.clock import today_local, utcnow_iso
from homebase.common.errors import ValidationError
from homebase.common.validation import validate_date, validate_title
from homebase.features import comments as comment_repo
from homebase.features import workflow

NOTE_MAX_LENGTH = 2000
# Cards overdue for longer than this don't notify: their notice was given then.
DUE_LOOKBACK_DAYS = 7

_COLUMNS = "id, title, note, remind_on, done_at, created_at"


def list_for(conn: sqlite3.Connection, user_id: int, include_done: bool = False) -> list[dict]:
    """The user's reminders, soonest first. Done ones only when asked for."""
    where = "" if include_done else " AND done_at IS NULL"
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM reminders WHERE user_id = ?{where} ORDER BY remind_on, id",
        (user_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def get(conn: sqlite3.Connection, user_id: int, reminder_id: int) -> Optional[dict]:
    row = conn.execute(f"SELECT {_COLUMNS} FROM reminders WHERE id = ? AND user_id = ?",
                       (reminder_id, user_id)).fetchone()
    return dict(row) if row else None


def _validate_note(note: Any) -> str:
    if note is None:
        return ""
    if not isinstance(note, str):
        raise ValidationError("note must be a string.")
    note = note.strip()
    if len(note) > NOTE_MAX_LENGTH:
        raise ValidationError(f"note must be at most {NOTE_MAX_LENGTH} characters.")
    return note


def _validate_remind_on(value: Any) -> str:
    remind_on = validate_date(value, "remind_on")
    if remind_on is None:
        raise ValidationError("remind_on is required (YYYY-MM-DD).")
    return remind_on


def create(conn: sqlite3.Connection, user_id: int, data: dict) -> dict:
    title = validate_title(data.get("title"))
    note = _validate_note(data.get("note"))
    remind_on = _validate_remind_on(data.get("remind_on"))
    with database.transaction(conn):
        cursor = conn.execute(
            "INSERT INTO reminders (user_id, title, note, remind_on, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, title, note, remind_on, utcnow_iso()),
        )
    return get(conn, user_id, cursor.lastrowid)


def update(conn: sqlite3.Connection, user_id: int, reminder_id: int, data: dict) -> Optional[dict]:
    """Change title, note, remind_on and/or done. None if it isn't the user's."""
    sets: dict[str, Any] = {}
    if "title" in data:
        sets["title"] = validate_title(data["title"])
    if "note" in data:
        sets["note"] = _validate_note(data["note"])
    if "remind_on" in data:
        sets["remind_on"] = _validate_remind_on(data["remind_on"])
        sets["notified_at"] = None   # a new date notifies again
    if "done" in data:
        if not isinstance(data["done"], bool):
            raise ValidationError("done must be true or false.")
        sets["done_at"] = utcnow_iso() if data["done"] else None
    with database.transaction(conn):
        before = get(conn, user_id, reminder_id)
        if before is None:
            return None
        if "done_at" in sets and bool(before["done_at"]) == data["done"]:
            del sets["done_at"]   # keep when it was first marked done
        if sets:
            assignments = ", ".join(f"{column} = ?" for column in sets)
            conn.execute(f"UPDATE reminders SET {assignments} WHERE id = ? AND user_id = ?",
                         (*sets.values(), reminder_id, user_id))
    return get(conn, user_id, reminder_id)


def delete(conn: sqlite3.Connection, user_id: int, reminder_id: int) -> Optional[dict]:
    """Delete and return the reminder, or None if it isn't the user's."""
    with database.transaction(conn):
        reminder = get(conn, user_id, reminder_id)
        if reminder is not None:
            conn.execute("DELETE FROM reminders WHERE id = ? AND user_id = ?", (reminder_id, user_id))
    return reminder


def _due_reminders(conn: sqlite3.Connection, user_id: int, today: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT id, title FROM reminders
        WHERE user_id = ? AND done_at IS NULL AND notified_at IS NULL AND remind_on <= ?
        ORDER BY remind_on, id
        """,
        (user_id, today),
    ).fetchall()
    return [dict(row) for row in rows]


def _due_cards(conn: sqlite3.Connection, user_id: int, today: str) -> list[dict]:
    """Owned, open cards due soon whose current due date hasn't notified yet."""
    day = date.fromisoformat(today)
    earliest = (day - timedelta(days=DUE_LOOKBACK_DAYS)).isoformat()
    latest = (day + timedelta(days=1)).isoformat()
    rows = conn.execute(
        """
        SELECT k.id, k.due_date FROM cards k
        WHERE k.owner_id = ? AND k.status != ? AND k.deleted_at IS NULL AND k.archived_at IS NULL
          AND k.due_date BETWEEN ? AND ?
          AND NOT EXISTS (SELECT 1 FROM notifications n
                          WHERE n.user_id = k.owner_id AND n.kind = 'due'
                            AND n.card_id = k.id AND n.detail = k.due_date)
        ORDER BY k.due_date, k.id
        """,
        (user_id, workflow.done_status(), earliest, latest),
    ).fetchall()
    return [dict(row) for row in rows]


def due_notices(conn: sqlite3.Connection, user_id: int) -> int:
    """Add the bell notifications for whatever has come due. Returns how many."""
    today = today_local()
    reminders = _due_reminders(conn, user_id, today)
    cards = _due_cards(conn, user_id, today)
    if not reminders and not cards:
        return 0   # the usual case, without taking the write lock
    added = 0
    now = utcnow_iso()
    with database.transaction(conn):
        # Checked again under the lock, so two polls can't both notify.
        for reminder in _due_reminders(conn, user_id, today):
            comment_repo.add_system_notification(conn, user_id, "reminder", detail=reminder["title"])
            conn.execute("UPDATE reminders SET notified_at = ? WHERE id = ?", (now, reminder["id"]))
            added += 1
        for card in _due_cards(conn, user_id, today):
            comment_repo.add_system_notification(conn, user_id, "due", card_id=card["id"],
                                                 detail=card["due_date"])
            added += 1
    return added
