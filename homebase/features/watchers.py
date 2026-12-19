"""Card watchers: people who hear about a card's changes besides its owner.

Whoever creates a card watches it. Anyone can watch a card or add someone
else; a watcher can be removed by themselves, the card's creator, whoever added
them, or an administrator. Watchers get bell notifications for comments,
column moves, owner changes and due date changes (see comments.notify_watchers).
"""

import sqlite3
from typing import Any, Optional

from homebase import database
from homebase.common.clock import utcnow_iso
from homebase.common.errors import ValidationError


def list_for(conn: sqlite3.Connection, card_id: int) -> list[dict]:
    """A card's watchers, in the order they were added."""
    rows = conn.execute(
        """
        SELECT u.id, u.username, u.name, w.added_by, w.created_at
        FROM card_watchers w JOIN users u ON u.id = w.user_id
        WHERE w.card_id = ?
        ORDER BY w.created_at, u.id
        """,
        (card_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def ids_for(conn: sqlite3.Connection, card_id: int) -> list[int]:
    """Watchers who are still active (deactivated accounts aren't notified)."""
    rows = conn.execute(
        """
        SELECT w.user_id FROM card_watchers w JOIN users u ON u.id = w.user_id
        WHERE w.card_id = ? AND u.active = 1 ORDER BY w.user_id
        """,
        (card_id,),
    ).fetchall()
    return [row["user_id"] for row in rows]


def _active_user(conn: sqlite3.Connection, user_id: Any) -> dict:
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        raise ValidationError("user_id must be a user id (integer).")
    row = conn.execute("SELECT id, username, name FROM users WHERE id = ? AND active = 1 AND role != 'dashboard'", (user_id,)).fetchone()
    if row is None:
        raise ValidationError(f"user {user_id} does not exist or is deactivated.")
    return dict(row)


def add(conn: sqlite3.Connection, card_id: int, user_id: Any, added_by: Optional[int]) -> tuple[dict, bool]:
    """Make a user watch a card. Returns (user, whether they were newly added)."""
    user = _active_user(conn, user_id)
    with database.transaction(conn):
        cursor = conn.execute(
            "INSERT OR IGNORE INTO card_watchers (card_id, user_id, added_by, created_at) VALUES (?, ?, ?, ?)",
            (card_id, user["id"], added_by, utcnow_iso()),
        )
    return user, cursor.rowcount > 0


def get(conn: sqlite3.Connection, card_id: int, user_id: int) -> Optional[dict]:
    row = conn.execute("SELECT * FROM card_watchers WHERE card_id = ? AND user_id = ?",
                       (card_id, user_id)).fetchone()
    return dict(row) if row else None


def remove(conn: sqlite3.Connection, card_id: int, user_id: int) -> bool:
    with database.transaction(conn):
        cursor = conn.execute("DELETE FROM card_watchers WHERE card_id = ? AND user_id = ?", (card_id, user_id))
    return cursor.rowcount > 0
