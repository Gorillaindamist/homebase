"""Reminders: private dated notes, and bell notices for things coming due.

Each user sees and changes only their own reminders; every query here is scoped
by user_id. due_notices() runs when the bell asks for news, so reminders need
no background job:

- a personal reminder notifies once on its date (notified_at records that, so
  pruning old notifications never brings it back);
- a card you own that isn't done notifies once when its due date is tomorrow,
  today or up to comments.DUE_LOOKBACK_DAYS past. Moving the due date re-arms it.

A repeating reminder never finishes: marking it done moves remind_on to the next
date on its schedule, counted from repeat_from, after both its current date and
today. Snoozing (a new remind_on) keeps the schedule; setting repeat restarts it
from the reminder's date. last_done_at records the latest tick (so it shows as done
recently) and last_done_on the date it was for: un-done puts it back on that date.
"""

import calendar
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
REPEATS = ("daily", "weekly", "monthly", "yearly")

_SELECT = """
    SELECT r.id, r.title, r.note, r.remind_on, r.done_at, r.created_at, r.repeat, r.repeat_from,
           r.card_id, k.title AS card_title, r.last_done_at, r.last_done_on
    FROM reminders r
    LEFT JOIN cards k ON k.id = r.card_id AND k.deleted_at IS NULL
"""


def list_for(conn: sqlite3.Connection, user_id: int, include_done: bool = False,
             card_id: Optional[int] = None) -> list[dict]:
    """The user's reminders, soonest first. Done ones only when asked for."""
    sql = _SELECT + " WHERE r.user_id = ?"
    params: list[Any] = [user_id]
    if not include_done:
        sql += " AND r.done_at IS NULL"
    if card_id is not None:
        sql += " AND r.card_id = ?"
        params.append(card_id)
    rows = conn.execute(sql + " ORDER BY r.remind_on, r.id", params).fetchall()
    return [dict(row) for row in rows]


def get(conn: sqlite3.Connection, user_id: int, reminder_id: int) -> Optional[dict]:
    row = conn.execute(_SELECT + " WHERE r.id = ? AND r.user_id = ?", (reminder_id, user_id)).fetchone()
    return dict(row) if row else None


# ---- dates -------------------------------------------------------------------

def _add_months(start: date, months: int) -> date:
    """`months` after `start`, on the same day or the month's last day if shorter."""
    index = start.month - 1 + months
    year, month = start.year + index // 12, index % 12 + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def next_occurrence(repeat: str, repeat_from: str, after: str) -> str:
    """The first date on the schedule that starts at repeat_from and is later than `after`."""
    start, limit = date.fromisoformat(repeat_from), date.fromisoformat(after)
    if repeat in ("daily", "weekly"):
        step = 1 if repeat == "daily" else 7
        passed = max(0, (limit - start).days // step + 1)
        return (start + timedelta(days=passed * step)).isoformat()
    months = 1 if repeat == "monthly" else 12
    count = max(0, ((limit.year - start.year) * 12 + limit.month - start.month) // months)
    candidate = _add_months(start, count * months)
    while candidate <= limit:
        count += 1
        candidate = _add_months(start, count * months)
    return candidate.isoformat()


# ---- validation ----------------------------------------------------------------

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


def _validate_repeat(value: Any) -> Optional[str]:
    if value in (None, "", "none"):
        return None
    if value not in REPEATS:
        raise ValidationError("repeat must be one of: " + ", ".join(REPEATS) + ", or null.")
    return value


def _live_card(conn: sqlite3.Connection, card_id: Any) -> Optional[dict]:
    """The card a reminder may link to (None/empty unlinks), or a 400."""
    if card_id in (None, ""):
        return None
    if isinstance(card_id, bool) or not isinstance(card_id, int):
        raise ValidationError("card_id must be a card id (integer) or null.")
    row = conn.execute("SELECT id, title FROM cards WHERE id = ? AND deleted_at IS NULL", (card_id,)).fetchone()
    if row is None:
        raise ValidationError(f"card {card_id} does not exist.")
    return dict(row)


# ---- changes -------------------------------------------------------------------

def create(conn: sqlite3.Connection, user_id: int, data: dict) -> dict:
    """{"title", "remind_on", "note"?, "repeat"?, "card_id"?}; a card's title is the default title."""
    card = _live_card(conn, data.get("card_id"))
    title = data.get("title")
    if card is not None and (title is None or (isinstance(title, str) and not title.strip())):
        title = card["title"]
    title = validate_title(title)
    note = _validate_note(data.get("note"))
    remind_on = _validate_remind_on(data.get("remind_on"))
    repeat = _validate_repeat(data.get("repeat"))
    with database.transaction(conn):
        cursor = conn.execute(
            """
            INSERT INTO reminders (user_id, title, note, remind_on, created_at, repeat, repeat_from, card_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, title, note, remind_on, utcnow_iso(), repeat, remind_on if repeat else None,
             card["id"] if card else None),
        )
    return get(conn, user_id, cursor.lastrowid)


def update(conn: sqlite3.Connection, user_id: int, reminder_id: int, data: dict) -> Optional[dict]:
    """Change title, note, remind_on, repeat, card_id and/or done. None if it isn't the user's.

    Done on a repeating reminder moves it to its next date instead; not done
    then undoes that last tick.
    """
    sets: dict[str, Any] = {}
    if "title" in data:
        sets["title"] = validate_title(data["title"])
    if "note" in data:
        sets["note"] = _validate_note(data["note"])
    if "remind_on" in data:
        sets["remind_on"] = _validate_remind_on(data["remind_on"])
        sets["notified_at"] = None   # a new date notifies again
    if "repeat" in data:
        sets["repeat"] = _validate_repeat(data["repeat"])
    if "card_id" in data:
        card = _live_card(conn, data["card_id"])
        sets["card_id"] = card["id"] if card else None
    if "done" in data and not isinstance(data["done"], bool):
        raise ValidationError("done must be true or false.")
    with database.transaction(conn):
        before = get(conn, user_id, reminder_id)
        if before is None:
            return None
        remind_on = sets.get("remind_on", before["remind_on"])
        repeat = sets.get("repeat", before["repeat"])
        if "repeat" in sets and sets["repeat"] != before["repeat"]:
            sets["repeat_from"] = remind_on if repeat else None   # a new schedule starts here
            sets["last_done_at"] = sets["last_done_on"] = None   # its last tick was on the old schedule
        if data.get("done") and repeat:
            # Repeating: on to the next date after both this one and today.
            after = max(remind_on, today_local())
            sets["remind_on"] = next_occurrence(repeat, sets.get("repeat_from", before["repeat_from"])
                                                or remind_on, after)
            sets["notified_at"] = None
            sets["done_at"] = None
            sets["last_done_at"] = utcnow_iso()
            sets["last_done_on"] = remind_on
        elif data.get("done") is False and repeat and before["last_done_on"]:
            # Undo the last tick: back to the date it was ticked for, already notified if due.
            sets["remind_on"] = before["last_done_on"]
            sets["notified_at"] = utcnow_iso() if before["last_done_on"] <= today_local() else None
            sets["last_done_at"] = None
            sets["last_done_on"] = None
        elif "done" in data and bool(before["done_at"]) != data["done"]:
            sets["done_at"] = utcnow_iso() if data["done"] else None   # keep when it was first marked done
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


# ---- bell ----------------------------------------------------------------------

def _due_reminders(conn: sqlite3.Connection, user_id: int, today: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT r.id, r.title, k.id AS card_id FROM reminders r
        LEFT JOIN cards k ON k.id = r.card_id AND k.deleted_at IS NULL
        WHERE r.user_id = ? AND r.done_at IS NULL AND r.notified_at IS NULL AND r.remind_on <= ?
        ORDER BY r.remind_on, r.id
        """,
        (user_id, today),
    ).fetchall()
    return [dict(row) for row in rows]


def _due_cards(conn: sqlite3.Connection, user_id: int, today: str) -> list[dict]:
    """Owned, open cards due soon whose current due date hasn't notified yet."""
    day = date.fromisoformat(today)
    earliest = (day - timedelta(days=comment_repo.DUE_LOOKBACK_DAYS)).isoformat()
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
    if not _due_reminders(conn, user_id, today) and not _due_cards(conn, user_id, today):
        return 0   # the usual case, without taking the write lock
    added = 0
    now = utcnow_iso()
    with database.transaction(conn):
        # Checked again under the lock, so two polls can't both notify.
        for reminder in _due_reminders(conn, user_id, today):
            comment_repo.add_system_notification(conn, user_id, "reminder", card_id=reminder["card_id"],
                                                 detail=reminder["title"], reminder_id=reminder["id"])
            conn.execute("UPDATE reminders SET notified_at = ? WHERE id = ?", (now, reminder["id"]))
            added += 1
        for card in _due_cards(conn, user_id, today):
            comment_repo.add_system_notification(conn, user_id, "due", card_id=card["id"],
                                                 detail=card["due_date"])
            added += 1
    return added
