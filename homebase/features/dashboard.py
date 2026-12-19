"""A dashboard account: a shared screen, such as the kitchen tablet, showing the household.

It isn't a person. It reads only what this module gives it and the weather (auth.DASHBOARD_ENDPOINTS
lists every endpoint it may call), never anything private: no reminders, no ideas, no findings' details,
no addresses. It can't own, watch or be @mentioned (people lookups skip role 'dashboard').
It can open a task to read it, read the shared notes board (never a private note), and leave a note: a public idea, for everyone to pick up or for one
person. It can't change tasks: ticking one off here would need a "who are you?" tap, so the right
person gets the credit.
"""

import sqlite3
from datetime import datetime, timedelta
from typing import Optional

from homebase.common.clock import now_local
from homebase import database
from homebase.common.errors import ValidationError
from homebase.features import automation, ideas, integrations, workflow
from homebase.features.comments import _notify
from homebase.features.cards import get_card

WEEK_DAYS = 7
MAX_TASKS = 60


def today_for_everyone(conn: sqlite3.Connection, now: Optional[datetime] = None) -> dict:
    """Open tasks someone is on, or due within the week (overdue included), grouped by person."""
    today = (now or now_local()).date()
    waiting, done = workflow.ordered_statuses()[0], workflow.done_status()
    rows = conn.execute(
        """
        SELECT k.id, k.title, k.status, k.due_date, k.owner_id,
               COALESCE(NULLIF(u.name, ''), u.username) AS owner
        FROM cards k LEFT JOIN users u ON u.id = k.owner_id
        WHERE k.status != :done AND k.deleted_at IS NULL AND k.archived_at IS NULL
          AND (k.status != :waiting OR k.due_date <= :end)
        ORDER BY k.due_date IS NULL, k.due_date, k.id
        LIMIT :limit
        """,
        {"done": done, "waiting": waiting, "end": (today + timedelta(days=WEEK_DAYS - 1)).isoformat(),
         "limit": MAX_TASKS},
    ).fetchall()
    people: dict = {}
    for row in rows:
        person = people.setdefault(row["owner_id"], {"owner_id": row["owner_id"], "name": row["owner"], "tasks": []})
        person["tasks"].append({"id": row["id"], "title": row["title"], "due_date": row["due_date"],
                                "started": row["status"] != waiting})
    # People by name; tasks nobody owns last.
    ordered = sorted(people.values(), key=lambda p: (p["owner_id"] is None, (p["name"] or "").lower()))
    return {"date": today.isoformat(), "people": ordered}


def calendar(conn: sqlite3.Connection, month: str) -> dict:
    """A month of dated tasks for the screen's Calendar ("YYYY-MM"). Each is shown on its due date,
    or its start date when it has no due date; done ones too, so the month reads true."""
    try:
        first = datetime.strptime(month, "%Y-%m").date()
    except (TypeError, ValueError):
        raise ValidationError("month must look like 2026-12.") from None
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    rows = conn.execute(
        """
        SELECT k.id, k.title, k.status, COALESCE(k.due_date, k.start_date) AS date,
               COALESCE(NULLIF(u.name, ''), u.username) AS owner
        FROM cards k LEFT JOIN users u ON u.id = k.owner_id
        WHERE k.deleted_at IS NULL AND k.archived_at IS NULL
          AND COALESCE(k.due_date, k.start_date) BETWEEN :first AND :last
        ORDER BY date, k.id
        """,
        {"first": first.isoformat(), "last": last.isoformat()},
    ).fetchall()
    done = workflow.done_status()
    return {"month": first.strftime("%Y-%m"),
            "tasks": [{"id": r["id"], "title": r["title"], "date": r["date"], "owner": r["owner"],
                       "done": r["status"] == done} for r in rows]}


def systems_summary(conn: sqlite3.Connection) -> dict:
    """How many watched systems are in each state, and the names (not addresses) of those with a problem."""
    systems = integrations.with_systems(conn, automation.list_systems(conn))
    counts: dict = {}
    for system in systems:
        counts[system["state"]] = counts.get(system["state"], 0) + 1
    trouble = sorted({s["system"] for s in systems if s["state"] in ("critical", "silent")})
    return {"counts": counts, "trouble": trouble}


def people(conn: sqlite3.Connection) -> list[dict]:
    """Who a note can be left for."""
    rows = conn.execute("SELECT id, COALESCE(NULLIF(name, ''), username) AS name FROM users "
                        "WHERE active = 1 AND role != 'dashboard' ORDER BY name COLLATE NOCASE")
    return [dict(row) for row in rows]


def task(conn: sqlite3.Connection, card_id: int) -> Optional[dict]:
    """One task to read on the screen: what it is, whose, when, which project. No comments or history."""
    card = get_card(conn, card_id)
    if card is None or card["archived_at"]:
        return None
    owner = conn.execute("SELECT COALESCE(NULLIF(name, ''), username) AS name FROM users WHERE id = ?",
                         (card["owner_id"],)).fetchone() if card["owner_id"] else None
    return {"id": card["id"], "title": card["title"], "description": card["description"],
            "status": workflow.label_for(card["status"]), "due_date": card["due_date"],
            "start_date": card["start_date"], "owner": owner and owner["name"], "project": card["epic_title"],
            "category": card["category"]}


MAX_NOTES = 60


def shared_notes(conn: sqlite3.Connection) -> list[dict]:
    """The open shared notes (public ideas), newest first, with their category's color for the paper and pin."""
    rows = conn.execute(
        """
        SELECT i.id, i.title, i.notes, i.category, c.color, i.created_by,
               COALESCE(NULLIF(u.name, ''), u.username) AS author, u.role = 'dashboard' AS everyones
        FROM ideas i
        LEFT JOIN users u ON u.id = i.created_by
        LEFT JOIN categories c ON c.name = i.category
        WHERE i.visibility = 'public' AND i.status = 'open'
        ORDER BY i.updated_at DESC, i.id DESC
        LIMIT ?
        """,
        (MAX_NOTES,),
    ).fetchall()
    return [{**dict(row), "everyones": bool(row["everyones"])} for row in rows]


CLOSE_AS = ("done", "removed")


def close_note(conn: sqlite3.Connection, idea_id: int, how: str, screen_id: int) -> Optional[dict]:
    """Take a shared note off the board, done or just removed, and tell whoever wrote it (bell and phone):
    kind 'note', detail "done|<title>" since the note itself is gone. A note the screen left belongs to
    nobody, so nobody is told. None if it isn't an open shared note."""
    if how not in CLOSE_AS:
        raise ValidationError("how must be done or removed.")
    with database.transaction(conn):
        note = conn.execute("SELECT id, title, created_by FROM ideas WHERE id = ? AND visibility = 'public' AND status = 'open'",
                            (idea_id,)).fetchone()
        if note is None:
            return None
        conn.execute("DELETE FROM ideas WHERE id = ?", (idea_id,))
        _notify(conn, note["created_by"], screen_id, "note", None, detail=f"{how}|{note['title']}")
    return dict(note)


def leave_note(conn: sqlite3.Connection, data: dict, screen_id: int) -> dict:
    """{"title", "notes"?, "for"? (a person's id)}: a public idea, everyone's unless it's for someone."""
    return ideas.create_idea(conn, {"title": data.get("title"), "notes": data.get("notes", ""),
                                    "for": data.get("for"), "private": False}, screen_id)


def show(conn: sqlite3.Connection, now: Optional[datetime] = None) -> dict:
    return {"today": today_for_everyone(conn, now), "systems": systems_summary(conn), "people": people(conn)}


