"""Ideas: things someone might want to do, before they're committed to the board.

An idea needs only a title; notes, a category and a rough size are optional.
It has no due date, priority or owner, and changing one never rings anyone.

- private (the default) -> only the person who wrote it sees it
- public                -> everyone sees it, AI accounts included; only the
                           person who wrote it can change, start or delete it
                           (admins may delete a public one)

A note left on a shared screen (a dashboard account, see dashboard.py) is a
public idea that belongs to everyone (`everyones`): anyone may change, start or
delete it, so whoever picks it up starts it. One left *for* someone is theirs.

Anyone may add an idea *for* someone else (`for`: a username or id), e.g. an
AI asked to "add that to my ideas": it is then that person's idea, and
`added_by` remembers who wrote it down. A private one added for someone is not
visible to the one who added it afterwards.

Status: `open`, `parked` ("not now", out of the way) or `started`: starting an
idea makes, owned by whoever started it and linked to the idea, either
- a card in the board's first column (title, notes, category), or
- an epic, for an idea too big for one card (title, notes, and the category's
  color), to fill with cards.
Starting a private idea puts that card or epic on the shared board. Once its
card is in the trash or its epic is deleted, it can be started again.

Layout: each person arranges ideas freely on their own canvas (`position`:
x as a fraction of the width, y in pixels, z the stacking order). Moving one
is per person, rings nobody and doesn't count as touching it for the nudge.

Once a month (from NUDGE_HOUR local time) each person with open ideas they
haven't touched for NUDGE_AFTER_DAYS gets one bell notification about them.

All SQL for ideas lives here, like cards.py.
"""

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from homebase import database
from homebase.common.clock import iso, now_local, utcnow_iso
from homebase.common.errors import ConflictError, ValidationError
from homebase.common.validation import validate_description, validate_title
from homebase.features import cards as card_repo
from homebase.features import comments as comment_repo
from homebase.features import epics as epic_repo
from homebase.features import workflow
from homebase.features.achievements import log_completions

SIZES = ("afternoon", "weekend", "project")
STATUSES = ("open", "parked")          # what PUT may set; "started" comes from start()
START_AS = ("card", "epic")
SCOPES = ("all", "mine")
MAX_Y = 100_000                        # pixels; far past any real canvas
NUDGE_AFTER_DAYS = 30
NUDGE_HOUR = 9                         # local time; nobody wants a nudge at midnight

_SELECT = """
    SELECT ideas.*, creator.username AS creator_name, creator.name AS creator_display,
           creator.role = 'dashboard' AS everyones,
           adder.username AS added_by_name,
           cards.status AS card_status,
           pos.x AS pos_x, pos.y AS pos_y, pos.z AS pos_z,
           ep.title AS epic_title,
           CASE WHEN cards.deleted_at IS NULL THEN cards.title END AS card_title
    FROM ideas
    LEFT JOIN users AS creator ON creator.id = ideas.created_by
    LEFT JOIN users AS adder ON adder.id = ideas.added_by
    LEFT JOIN cards ON cards.id = ideas.card_id
    LEFT JOIN epics AS ep ON ep.id = ideas.epic_id
    LEFT JOIN idea_positions AS pos ON pos.idea_id = ideas.id AND pos.user_id = :viewer
"""


def _idea(row) -> dict:
    idea = dict(row)
    idea["private"] = idea.pop("visibility") == "private"
    idea["everyones"] = bool(idea["everyones"])
    if idea["card_title"] is None:   # the card was deleted or is in the trash
        idea["card_status"] = None
    return idea


# ---------------------------------------------------------------------------
# Reading: what someone may see
# ---------------------------------------------------------------------------

def list_ideas(conn: sqlite3.Connection, user_id: int, scope: str = "all") -> list[dict]:
    """`all`: your own ideas and everyone's public ones. `mine`: only yours."""
    if scope not in SCOPES:
        raise ValidationError("scope must be one of: " + ", ".join(SCOPES) + ".")
    where = "ideas.created_by = :viewer" if scope == "mine" else \
        "(ideas.created_by = :viewer OR ideas.visibility = 'public')"
    rows = conn.execute(
        f"{_SELECT} WHERE {where} ORDER BY ideas.updated_at DESC, ideas.id DESC", {"viewer": user_id}
    ).fetchall()
    return [_idea(row) for row in rows]


def get_idea(conn: sqlite3.Connection, idea_id: int, user_id: int) -> Optional[dict]:
    """One idea, or None if it doesn't exist or is someone else's private one
    (the two look the same, so a private idea's existence doesn't leak)."""
    row = conn.execute(
        f"{_SELECT} WHERE ideas.id = :idea AND (ideas.created_by = :viewer OR ideas.visibility = 'public')",
        {"idea": idea_id, "viewer": user_id},
    ).fetchone()
    return _idea(row) if row else None


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def _size(value: Any) -> Optional[str]:
    if value in (None, ""):
        return None
    if value not in SIZES:
        raise ValidationError("size must be one of: " + ", ".join(SIZES) + ", or null.")
    return value


def _private(value: Any) -> str:
    if not isinstance(value, bool):
        raise ValidationError("private must be true or false.")
    return "private" if value else "public"


def _status(value: Any) -> str:
    if value not in STATUSES:
        raise ValidationError("status must be one of: " + ", ".join(STATUSES)
                              + " (start an idea with POST /api/ideas/<id>/start).")
    return value


def _for(conn: sqlite3.Connection, value: Any, user_id: int) -> int:
    """Whose idea it is: `for` as an active username or id, else the caller."""
    if value in (None, ""):
        return user_id
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValidationError("for must be a username or user id.")
    column = "id" if isinstance(value, int) else "username"
    row = conn.execute(f"SELECT id FROM users WHERE {column} = ? AND active = 1 AND role != 'dashboard'",
                       (value.strip() if isinstance(value, str) else value,)).fetchone()
    if row is None:
        raise ValidationError(f"for: {value!r} is not an active user.")
    return row["id"]


def create_idea(conn: sqlite3.Connection, data: dict, user_id: int) -> dict:
    """Returns the new idea, even when it was added privately for someone else."""
    owner = _for(conn, data.get("for"), user_id)
    title = validate_title(data.get("title"))
    notes = validate_description(data.get("notes", ""))
    category = card_repo._validate_category(conn, data.get("category"))
    size = _size(data.get("size"))
    visibility = _private(data.get("private", True))
    now = utcnow_iso()
    cursor = conn.execute(
        """
        INSERT INTO ideas (title, notes, category, size, visibility, created_by, added_by,
                           created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (title, notes, category, size, visibility, owner, user_id, now, now),
    )
    conn.commit()
    return get_idea(conn, cursor.lastrowid, owner)


def update_idea(conn: sqlite3.Connection, idea: dict, data: dict, user_id: int) -> dict:
    """Change the fields given. The caller has checked `idea` is the user's own."""
    if idea["status"] == "started" and "status" in data:
        raise ValidationError("This idea is already started; it's in Tasks.")
    fields = {}
    if "title" in data:
        fields["title"] = validate_title(data["title"])
    if "notes" in data:
        fields["notes"] = validate_description(data["notes"])
    if "category" in data:
        fields["category"] = card_repo._validate_category(conn, data["category"])
    if "size" in data:
        fields["size"] = _size(data["size"])
    if "private" in data:
        fields["visibility"] = _private(data["private"])
    if "status" in data:
        fields["status"] = _status(data["status"])
    if fields:
        fields["updated_at"] = utcnow_iso()
        sets = ", ".join(f"{column} = ?" for column in fields)
        conn.execute(f"UPDATE ideas SET {sets} WHERE id = ?", (*fields.values(), idea["id"]))
        conn.commit()
    return get_idea(conn, idea["id"], user_id)


def move_idea(conn: sqlite3.Connection, idea: dict, data: dict, user_id: int) -> dict:
    """Put an idea at (x, y) on this person's canvas, on top of the others."""
    x, y = data.get("x"), data.get("y")
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not 0 <= x <= 1:
        raise ValidationError("x must be a number from 0 to 1 (a fraction of the canvas width).")
    if isinstance(y, bool) or not isinstance(y, (int, float)) or not 0 <= y <= MAX_Y:
        raise ValidationError(f"y must be a number of pixels from 0 to {MAX_Y}.")
    with database.transaction(conn):
        top = conn.execute("SELECT COALESCE(MAX(z), 0) FROM idea_positions WHERE user_id = ?",
                           (user_id,)).fetchone()[0]
        conn.execute(
            """
            INSERT INTO idea_positions (user_id, idea_id, x, y, z) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (user_id, idea_id) DO UPDATE SET x = excluded.x, y = excluded.y, z = excluded.z
            """,
            (user_id, idea["id"], float(x), int(round(y)), top + 1),
        )
    return get_idea(conn, idea["id"], user_id)


def delete_idea(conn: sqlite3.Connection, idea_id: int) -> None:
    log_completions(conn)
    conn.execute("DELETE FROM ideas WHERE id = ?", (idea_id,))
    conn.commit()


def is_live(idea: dict) -> bool:
    """Started, and its card or epic is still there."""
    return idea["status"] == "started" and (idea["card_title"] is not None or idea["epic_title"] is not None)


def start_idea(conn: sqlite3.Connection, idea: dict, user_id: int, kind: Any = "card") -> tuple[dict, dict]:
    """Make a card (in the board's first column) or an epic from the idea.
    Returns (idea, the new card or epic)."""
    if kind not in START_AS:
        raise ValidationError("as must be one of: " + ", ".join(START_AS) + ".")
    with database.transaction(conn):
        # Checked again under the write lock, so two requests can't both start it.
        idea = get_idea(conn, idea["id"], user_id)
        if idea is None:
            raise ConflictError("This idea was just deleted.")
        if is_live(idea):
            raise ValidationError("This idea is already started; its " +
                                  ("epic" if idea["epic_title"] is not None else "card") + " is on the board.")
        if kind == "epic":
            made = _start_as_epic(conn, idea, user_id)
        else:
            made = card_repo.create_card(
                conn, title=idea["title"], description=idea["notes"],
                status=workflow.ordered_statuses()[0], category=idea["category"],
                created_by=user_id, owner=user_id,
            )
            conn.execute("UPDATE ideas SET status = 'started', card_id = ?, epic_id = NULL, updated_at = ? "
                         "WHERE id = ?", (made["id"], utcnow_iso(), idea["id"]))
    return get_idea(conn, idea["id"], user_id), made


def _start_as_epic(conn: sqlite3.Connection, idea: dict, user_id: int) -> dict:
    """Inside start_idea()'s transaction. Returns the new epic."""
    # The epic takes the category's color (categories and epics share a palette).
    color = None
    if idea["category"]:
        row = conn.execute("SELECT color FROM categories WHERE name = ?", (idea["category"],)).fetchone()
        color = row["color"] if row else None
    data = {"title": idea["title"], "description": idea["notes"], "owner": user_id}
    if color:
        data["color"] = color
    epic = epic_repo.create_epic(conn, data, user_id)
    conn.execute("UPDATE ideas SET status = 'started', epic_id = ?, card_id = NULL, updated_at = ? "
                 "WHERE id = ?", (epic["id"], utcnow_iso(), idea["id"]))
    return epic


# ---------------------------------------------------------------------------
# The monthly nudge (run by the background worker, see system/scheduler.py)
# ---------------------------------------------------------------------------

def _stale_counts(conn: sqlite3.Connection, cutoff: str, month: str) -> list[sqlite3.Row]:
    """(user, how many) for people with open ideas untouched since `cutoff`
    who haven't been nudged this month."""
    return conn.execute(
        """
        SELECT ideas.created_by AS user_id, COUNT(*) AS waiting
        FROM ideas JOIN users ON users.id = ideas.created_by AND users.active = 1 AND users.role != 'dashboard'
        WHERE ideas.status = 'open' AND ideas.updated_at < ?
          AND NOT EXISTS (SELECT 1 FROM idea_nudges n
                          WHERE n.user_id = ideas.created_by AND n.month = ?)
        GROUP BY ideas.created_by
        """,
        (cutoff, month),
    ).fetchall()


def monthly_nudges(conn: sqlite3.Connection, now: Optional[datetime] = None) -> int:
    """Nudge everyone who is due this month. Returns how many were nudged."""
    local = now or now_local()
    if local.hour < NUDGE_HOUR:
        return 0
    month = local.strftime("%Y-%m")
    cutoff = iso(local.astimezone(timezone.utc) - timedelta(days=NUDGE_AFTER_DAYS))
    if not _stale_counts(conn, cutoff, month):
        return 0   # the usual case, without taking the write lock
    with database.transaction(conn):
        due = _stale_counts(conn, cutoff, month)   # again, under the lock
        for row in due:
            comment_repo.add_system_notification(conn, row["user_id"], "ideas", detail=str(row["waiting"]))
            conn.execute(
                "INSERT INTO idea_nudges (user_id, month) VALUES (?, ?) "
                "ON CONFLICT (user_id) DO UPDATE SET month = excluded.month",
                (row["user_id"], month),
            )
    return len(due)
