"""Card comments, @mentions, and per-user notifications (the bell).

Who gets notified (never the person who did it):

- `mention`  - you were @mentioned in a comment
- `comment`  - someone commented on a card you own (unless they also
               mentioned you, which already notified you)
- `assigned` - a card was assigned to you
- `moved`    - someone moved a card you own to another column
- `epic_assigned` - an epic was assigned to you
- `automation` - an automated scan created a card for you (detail = severity)

All SQL for comments and notifications lives here, like cards.py.
"""

import re
import sqlite3
from datetime import date, timedelta
from typing import Optional

from homebase import database
from homebase.common.clock import today_local, utcnow_iso
from homebase.common.errors import ValidationError
from homebase.features import activity, watchers

COMMENT_MAX_LENGTH = 2000
# Each user keeps at most this many notifications; older ones are pruned.
NOTIFICATIONS_KEPT = 200
# Cards overdue for longer than this don't get a due notice (see reminders.py).
# Until then their notice is kept past NOTIFICATIONS_KEPT: it is how
# reminders.py knows the card was already announced.
DUE_LOOKBACK_DAYS = 7

# "@name" where name follows the username rules (letters, digits, . _ -),
# not preceded by a word character (so emails like a@b.com don't match).
_MENTION_RE = re.compile(r"(?<![A-Za-z0-9_.@-])@([A-Za-z0-9_.-]{3,50})")


def mentioned_users(conn: sqlite3.Connection, body: str) -> list[sqlite3.Row]:
    """Active users @mentioned in `body`, each once, in order of appearance.

    A trailing '.', '-' or '_' is dropped when the name with it doesn't exist,
    so "thanks @bob." finds bob.
    """
    found: list[sqlite3.Row] = []
    seen: set[int] = set()
    for match in _MENTION_RE.finditer(body):
        candidate = match.group(1)
        user = None
        while len(candidate) >= 3:
            user = conn.execute(
                "SELECT id, username FROM users WHERE username = ? AND active = 1 AND role != 'dashboard'",
                (candidate,),
            ).fetchone()
            if user is not None or candidate[-1] not in "._-":
                break
            candidate = candidate[:-1]
        if user is not None and user["id"] not in seen:
            seen.add(user["id"])
            found.append(user)
    return found


def get_comment(conn: sqlite3.Connection, comment_id: int) -> Optional[dict]:
    row = conn.execute(
        """
        SELECT c.id, c.card_id, c.user_id, u.username, u.name, c.body, c.created_at
        FROM card_comments c JOIN users u ON u.id = c.user_id
        WHERE c.id = ?
        """,
        (comment_id,),
    ).fetchone()
    return dict(row) if row else None


def list_comments(conn: sqlite3.Connection, card_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT c.id, c.card_id, c.user_id, u.username, u.name, c.body, c.created_at
        FROM card_comments c JOIN users u ON u.id = c.user_id
        WHERE c.card_id = ?
        ORDER BY c.id
        """,
        (card_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _validate_body(body) -> str:
    if not isinstance(body, str) or not body.strip():
        raise ValidationError("body is required and must be a non-empty string.")
    body = body.strip()
    if len(body) > COMMENT_MAX_LENGTH:
        raise ValidationError(f"body must be at most {COMMENT_MAX_LENGTH} characters.")
    return body


def _notify(conn: sqlite3.Connection, user_id, actor_id, kind: str, card_id,
            comment_id=None, detail=None, epic_id=None, reminder_id=None) -> bool:
    """Queue one notification (no commit). Never notifies the actor."""
    if user_id is None or user_id == actor_id:
        return False
    conn.execute(
        """
        INSERT INTO notifications (user_id, actor_id, kind, card_id, comment_id, epic_id, detail,
                                   created_at, reminder_id, actor_key)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, actor_id, kind, card_id, comment_id, epic_id, detail, utcnow_iso(), reminder_id,
         activity.actor_key() if actor_id is not None else None),
    )
    still_due = (date.fromisoformat(today_local()) - timedelta(days=DUE_LOOKBACK_DAYS)).isoformat()
    conn.execute(
        """
        DELETE FROM notifications WHERE user_id = ? AND NOT (kind = 'due' AND detail >= ?) AND id NOT IN (
            SELECT id FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT ?)
        """,
        (user_id, still_due, user_id, NOTIFICATIONS_KEPT),
    )
    return True


def notify(conn: sqlite3.Connection, user_id, actor_id, kind: str, card_id,
           detail=None, epic_id=None) -> bool:
    """Notify one user about a card or epic change, and commit. Never notifies the actor."""
    if user_id is None or user_id == actor_id:
        return False   # nothing to write, so don't wait for the write lock
    with database.transaction(conn):
        return _notify(conn, user_id, actor_id, kind, card_id, detail=detail, epic_id=epic_id)


def add_system_notification(conn: sqlite3.Connection, user_id: int, kind: str,
                            card_id=None, detail=None, reminder_id=None) -> None:
    """Queue a notification from Homebase itself (no commit; call inside a transaction)."""
    _notify(conn, user_id, None, kind, card_id, detail=detail, reminder_id=reminder_id)


def notify_once(conn: sqlite3.Connection, user_id: int, kind: str, detail: str) -> None:
    """A notification from Homebase itself, unless the user already has this one."""
    def already() -> bool:
        return conn.execute("SELECT 1 FROM notifications WHERE user_id = ? AND kind = ? AND detail = ?",
                            (user_id, kind, detail)).fetchone() is not None
    if already():
        return   # the usual case, without taking the write lock
    with database.transaction(conn):
        if not already():
            _notify(conn, user_id, None, kind, None, detail=detail)


def create_comment(conn: sqlite3.Connection, card: dict, author_id: int, body) -> tuple[dict, list[str]]:
    """Add a comment and notify mentioned users and the card's owner.

    Returns (comment, [mentioned usernames]).
    """
    clean = _validate_body(body)
    with database.transaction(conn):
        cursor = conn.execute(
            "INSERT INTO card_comments (card_id, user_id, body, created_at) VALUES (?, ?, ?, ?)",
            (card["id"], author_id, clean, utcnow_iso()),
        )
        comment_id = cursor.lastrowid
        mentioned = mentioned_users(conn, clean)
        notified = set()
        for user in mentioned:
            if _notify(conn, user["id"], author_id, "mention", card["id"], comment_id):
                notified.add(user["id"])
        owner = card.get("owner_id")
        if owner is not None and owner not in notified:
            _notify(conn, owner, author_id, "comment", card["id"], comment_id)
            notified.add(owner)
        for watcher in watchers.ids_for(conn, card["id"]):
            if watcher not in notified:
                _notify(conn, watcher, author_id, "watch", card["id"], comment_id, detail="commented")
    return get_comment(conn, comment_id), [u["username"] for u in mentioned]


def notify_watchers(conn: sqlite3.Connection, card_id: int, actor_id, detail: str, skip=()) -> int:
    """Tell a card's watchers what changed (`detail`, see routes/cards.py), and commit.

    Never the actor, nor anyone in `skip` (who already heard about this change).
    """
    targets = [uid for uid in watchers.ids_for(conn, card_id) if uid != actor_id and uid not in skip]
    if not targets:
        return 0   # nothing to write, so don't wait for the write lock
    with database.transaction(conn):
        for uid in targets:
            _notify(conn, uid, actor_id, "watch", card_id, detail=detail)
    return len(targets)


def delete_comment(conn: sqlite3.Connection, comment_id: int) -> bool:
    cursor = conn.execute("DELETE FROM card_comments WHERE id = ?", (comment_id,))
    conn.commit()
    return cursor.rowcount > 0


def list_notifications(conn: sqlite3.Connection, user_id: int, limit: int) -> dict:
    rows = conn.execute(
        """
        SELECT n.id, n.kind, n.card_id, n.comment_id, n.epic_id, n.detail, n.created_at, n.read_at,
               n.reminder_id, r.repeat AS reminder_repeat,
               a.username AS actor, a.name AS actor_name, n.actor_key,
               k.title AS card_title, e.title AS epic_title,
               SUBSTR(c.body, 1, 160) AS excerpt
        FROM notifications n
        LEFT JOIN users a ON a.id = n.actor_id
        LEFT JOIN cards k ON k.id = n.card_id
        LEFT JOIN card_comments c ON c.id = n.comment_id
        LEFT JOIN epics e ON e.id = n.epic_id
        LEFT JOIN reminders r ON r.id = n.reminder_id
        WHERE n.user_id = ? AND (k.id IS NULL OR k.deleted_at IS NULL)
        ORDER BY n.id DESC
        LIMIT ?
        """,
        (user_id, limit),
    ).fetchall()
    return {"unread": unread_count(conn, user_id), "items": [dict(row) for row in rows]}


def unread_count(conn: sqlite3.Connection, user_id: int) -> int:
    """The bell's number, and the phone badge's (push.py).

    Notifications about cards in the trash stay hidden until the card is restored.
    """
    return conn.execute(
        """
        SELECT COUNT(*) FROM notifications n LEFT JOIN cards k ON k.id = n.card_id
        WHERE n.user_id = ? AND n.read_at IS NULL AND (k.id IS NULL OR k.deleted_at IS NULL)
        """,
        (user_id,),
    ).fetchone()[0]


def mark_read(conn: sqlite3.Connection, user_id: int, ids=None) -> int:
    """Mark the user's notifications read: the given ids, or all of them."""
    now = utcnow_iso()
    if ids is None:
        cursor = conn.execute(
            "UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL",
            (now, user_id),
        )
    else:
        if not isinstance(ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
            raise ValidationError("ids must be a list of notification ids.")
        if not ids:
            return 0
        marks = ",".join("?" * len(ids))
        cursor = conn.execute(
            f"UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL AND id IN ({marks})",
            (now, user_id, *ids),
        )
    conn.commit()
    return cursor.rowcount
