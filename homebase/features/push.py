"""Phone notifications (Web Push): devices, the delivery queue, and what an alert says.

How a bell notification reaches a phone:

1. `_notify` (comments.py) inserts it with push_queued_at NULL, as always.
2. The background worker (system/scheduler.py) calls `queue`: one
   push_deliveries row per device of that user that existed when the
   notification was made, then sets push_queued_at. Old notifications never go
   to a new device, and the migration marks everything from before as queued.
3. `claim` marks a batch "sending" and commits; `deliver` encrypts and posts
   each with no transaction open (push_endpoints.py), after re-reading the
   device: one that moved to someone else since `claim` gets nothing; `record`
   stores the outcome in its own short transaction.
4. 404/410 means the browser dropped the subscription: the device is deleted.
   429, 5xx and network trouble retry with exponential backoff (honoring
   Retry-After) up to MAX_ATTEMPTS; other answers fail. Nothing is sent after
   PUSH_TTL.

Devices belong to the user signed in when the browser subscribed. The same
browser subscribing for someone else moves it to them and drops what was still
waiting for the previous owner.
"""

import base64
import binascii
import json
import logging
import random
import sqlite3
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

from flask import has_app_context
from pywebpush import WebPusher

from homebase import config, database
from homebase.common.clock import iso, parse_iso, today_local, utcnow_iso
from homebase.common.errors import ValidationError
from homebase.features import activity, push_endpoints, push_keys
from homebase.features import comments as comment_repo

logger = logging.getLogger("homebase")

MAX_ATTEMPTS = 6
BACKOFF_BASE = 30          # seconds; doubles each attempt
BACKOFF_CAP = 3600
CLAIM_BATCH = 50
STUCK_AFTER = timedelta(minutes=5)
KEEP_FINISHED = timedelta(days=7)
LABEL_MAX_LENGTH = 60
DEVICES_PER_USER = 20
VAPID_EXP = 12 * 3600
HIDDEN_BODY = "You have a new notification."
# Alerts have no title of their own: phones already show the app's name
# ("Homebase"), and a title of "Homebase" too read "Homebase from Homebase".
URGENT_KINDS = {"reminder", "due", "mention", "assigned", "automation"}

# What each person can turn off for their phones; the bell always keeps
# everything. key: (label, on by default, admins only). Off by default: the
# ones that come in bursts while someone tidies the board.
PUSH_TYPES = {
    "mention": ("Someone mentions me", True, False),
    "comment": ("Comments on my tasks", True, False),
    "assigned": ("Tasks or projects assigned to me", True, False),
    "watch_comment": ("Comments on tasks I watch, and being added as a watcher", True, False),
    "watch_change": ("Other changes to tasks I watch", False, False),
    "moved": ("Someone moves my task", False, False),
    "reminder": ("My reminders", True, False),
    "due": ("My tasks coming due", True, False),
    "automation": ("Automated findings assigned to me", True, False),
    "ideas": ("Monthly nudge about my notes", True, False),
    "note": ("My notes done or removed on a shared screen", True, False),
    "certificate": ("HTTPS certificate expiring", True, True),
}
# A notification's type, from its kind (and detail, for watchers), in SQL.
_TYPE_SQL = """CASE WHEN n.kind = 'watch' AND n.detail = 'commented' THEN 'watch_comment'
                    WHEN n.kind = 'watch_added' THEN 'watch_comment'
                    WHEN n.kind = 'watch' THEN 'watch_change'
                    WHEN n.kind = 'epic_assigned' THEN 'assigned'
                    ELSE n.kind END"""
_OFF_BY_DEFAULT = ", ".join(f"'{key}'" for key, (_, on, _) in PUSH_TYPES.items() if not on)
_WANTED_SQL = f"""COALESCE((SELECT p.enabled FROM push_preferences p
                            WHERE p.user_id = n.user_id AND p.type = {_TYPE_SQL}),
                           CASE WHEN {_TYPE_SQL} IN ({_OFF_BY_DEFAULT}) THEN 0 ELSE 1 END) = 1"""

# Rate limits: (events allowed, window in seconds).
LIMIT_CHANGES = (20, 600)
LIMIT_TEST = (5, 600)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def enabled() -> bool:
    return push_keys.disabled_reason() is None


# ---------------------------------------------------------------- rate limits

def rate_limited(conn: sqlite3.Connection, key: str, limit: tuple[int, int]) -> int:
    """Count one event for `key`. Returns seconds to wait if over the limit, else 0."""
    allowed, window = limit
    now = _now()
    cutoff = iso(now - timedelta(seconds=window))
    with database.transaction(conn):
        conn.execute("DELETE FROM rate_events WHERE key = ? AND at <= ?", (key, cutoff))
        rows = conn.execute("SELECT at FROM rate_events WHERE key = ? ORDER BY at", (key,)).fetchall()
        if len(rows) >= allowed:
            oldest = parse_iso(rows[len(rows) - allowed]["at"])
            return max(1, int((oldest + timedelta(seconds=window) - now).total_seconds()) + 1)
        conn.execute("INSERT INTO rate_events (key, at) VALUES (?, ?)", (key, iso(now)))
    return 0


# -------------------------------------------------------------------- devices

def _b64(value, name: str, length: int, first: int | None = None) -> str:
    if not isinstance(value, str) or len(value) > 200:
        raise ValidationError(f"keys.{name} is missing or invalid.")
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError):
        raise ValidationError(f"keys.{name} is missing or invalid.") from None
    if len(raw) != length or (first is not None and raw[0] != first):
        raise ValidationError(f"keys.{name} is missing or invalid.")
    return value


def _label(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or len(value.strip()) > LABEL_MAX_LENGTH:
        raise ValidationError(f"label must be text of at most {LABEL_MAX_LENGTH} characters.")
    return value.strip()


GONE_REASON = "the push service says this browser's subscription no longer exists ({status})"


def _device_info(conn: sqlite3.Connection, device_id) -> dict | None:
    row = conn.execute("SELECT s.id, s.label, u.username FROM push_subscriptions s JOIN users u ON u.id = s.user_id"
                       " WHERE s.id = ?", (device_id,)).fetchone()
    return dict(row) if row else None


def log_device(action: str, device: dict | None, reason: str | None = None, **actor) -> None:
    """One line in the Activity log when a device starts or stops getting alerts.

    That log is capped (ACTIVITY_LOG_MAX_BYTES, see activity.py), and these are
    rare: re-registering the same device or renaming it writes nothing.
    Outside the app (some tests) there is no log to write to.
    """
    if device is None or not has_app_context():
        return
    name = f"{device['label'] or 'Device'} of {device['username']}" + (f" ({reason})" if reason else "")
    activity.record(action, name=name, target_user=device["username"], device_id=device["id"],
                    reason=reason, **actor)


def public_device(row) -> dict:
    return {
        "id": row["id"], "label": row["label"] or "Device", "hide_content": bool(row["hide_content"]),
        "created_at": row["created_at"], "last_success_at": row["last_success_at"],
        "last_failure_at": row["last_failure_at"],
    }


def subscribe(conn: sqlite3.Connection, user_id: int, data: dict) -> dict:
    """Save this browser's subscription for `user_id` (an upsert). Returns the device."""
    endpoint = data.get("endpoint")
    push_endpoints.validate(endpoint)
    keys = data.get("keys")
    if not isinstance(keys, dict):
        raise ValidationError("keys must be an object with p256dh and auth.")
    p256dh = _b64(keys.get("p256dh"), "p256dh", 65, first=4)
    auth = _b64(keys.get("auth"), "auth", 16)
    label = _label(data.get("label")) if "label" in data else None
    hide = data.get("hide_content")
    if hide is not None and not isinstance(hide, bool):
        raise ValidationError("hide_content must be true or false.")
    now = utcnow_iso()
    reason = "new"
    with database.transaction(conn):
        row = conn.execute("SELECT * FROM push_subscriptions WHERE endpoint = ?", (endpoint,)).fetchone()
        if row is None:
            count = conn.execute("SELECT COUNT(*) FROM push_subscriptions WHERE user_id = ?",
                                 (user_id,)).fetchone()[0]
            if count >= DEVICES_PER_USER:
                raise ValidationError(f"You already have {DEVICES_PER_USER} devices. Remove one first.")
            cursor = conn.execute(
                """INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, label, hide_content, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (user_id, endpoint, p256dh, auth, label or "", int(bool(hide)), now))
            device_id = cursor.lastrowid
        elif row["user_id"] != user_id:
            # Someone else signed in on this browser: it's theirs now, and
            # nothing still waiting for the previous owner goes to it.
            conn.execute("DELETE FROM push_deliveries WHERE subscription_id = ? AND status IN ('pending', 'sending')",
                         (row["id"],))
            conn.execute(
                """UPDATE push_subscriptions SET user_id = ?, p256dh = ?, auth = ?, label = ?, hide_content = ?,
                          created_at = ?, last_success_at = NULL, last_failure_at = NULL WHERE id = ?""",
                (user_id, p256dh, auth, label or "", int(bool(hide)), now, row["id"]))
            device_id = row["id"]
            previous = conn.execute("SELECT username FROM users WHERE id = ?", (row["user_id"],)).fetchone()
            reason = f"moved from {previous['username'] if previous else 'a removed account'}: they signed in on this browser before"
        else:
            reason = None   # the same browser again: not a change worth a log line
            conn.execute(
                "UPDATE push_subscriptions SET p256dh = ?, auth = ?, label = ?, hide_content = ? WHERE id = ?",
                (p256dh, auth, row["label"] if label is None else label,
                 row["hide_content"] if hide is None else int(hide), row["id"]))
            device_id = row["id"]
    if reason:
        log_device("push.device_add", _device_info(conn, device_id), None if reason == "new" else reason)
    return public_device(conn.execute("SELECT * FROM push_subscriptions WHERE id = ?", (device_id,)).fetchone())


def list_devices(conn: sqlite3.Connection, user_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM push_subscriptions WHERE user_id = ? ORDER BY id", (user_id,))
    return [public_device(row) for row in rows]


def get_device(conn: sqlite3.Connection, user_id: int, device_id) -> sqlite3.Row | None:
    """The device if it's this user's, else None (so others' look like they don't exist)."""
    if not isinstance(device_id, int) or isinstance(device_id, bool):
        return None
    return conn.execute("SELECT * FROM push_subscriptions WHERE id = ? AND user_id = ?",
                        (device_id, user_id)).fetchone()


def update_device(conn: sqlite3.Connection, user_id: int, device_id: int, data: dict) -> dict | None:
    if not data or set(data) - {"label", "hide_content"}:
        raise ValidationError("Provide label or hide_content.")
    label = _label(data["label"]) if "label" in data else None
    hide = data.get("hide_content")
    if "hide_content" in data and not isinstance(hide, bool):
        raise ValidationError("hide_content must be true or false.")
    with database.transaction(conn):
        row = get_device(conn, user_id, device_id)
        if row is None:
            return None
        conn.execute("UPDATE push_subscriptions SET label = ?, hide_content = ? WHERE id = ?",
                     (row["label"] if label is None else label,
                      row["hide_content"] if hide is None else int(hide), device_id))
    return public_device(get_device(conn, user_id, device_id))


def delete_device(conn: sqlite3.Connection, user_id: int, device_id, reason: str) -> bool:
    if get_device(conn, user_id, device_id) is None:
        return False
    info = _device_info(conn, device_id)
    with database.transaction(conn):
        cursor = conn.execute("DELETE FROM push_subscriptions WHERE id = ? AND user_id = ?", (device_id, user_id))
    if cursor.rowcount:
        log_device("push.device_remove", info, reason)
    return cursor.rowcount > 0


def delete_all_for_user(conn: sqlite3.Connection, user_id: int) -> list[dict]:
    """No commit: called inside the caller's transaction (deactivation, password reset).

    Returns the removed devices, for the caller to log once it has committed.
    """
    removed = [_device_info(conn, row["id"]) for row in
               conn.execute("SELECT id FROM push_subscriptions WHERE user_id = ? ORDER BY id", (user_id,)).fetchall()]
    conn.execute("DELETE FROM push_subscriptions WHERE user_id = ?", (user_id,))
    return [device for device in removed if device]


# -------------------------------------------------------------- preferences

def preferences(conn: sqlite3.Connection, user) -> list[dict]:
    """The kinds this person may choose, with their current choice."""
    chosen = {row["type"]: bool(row["enabled"]) for row in
              conn.execute("SELECT type, enabled FROM push_preferences WHERE user_id = ?", (user["id"],))}
    return [{"key": key, "label": label, "enabled": chosen.get(key, on), "default": on}
            for key, (label, on, admins) in PUSH_TYPES.items() if not admins or user["role"] == "admin"]


def set_preferences(conn: sqlite3.Connection, user, data: dict) -> list[dict]:
    """Save {type: true/false, ...}; types not given keep their choice."""
    allowed = {item["key"] for item in preferences(conn, user)}
    if not data or set(data) - allowed:
        raise ValidationError("Give one or more of: " + ", ".join(sorted(allowed)) + ".")
    if not all(isinstance(value, bool) for value in data.values()):
        raise ValidationError("Each choice must be true or false.")
    with database.transaction(conn):
        for key, value in data.items():
            conn.execute("""INSERT INTO push_preferences (user_id, type, enabled) VALUES (?, ?, ?)
                            ON CONFLICT (user_id, type) DO UPDATE SET enabled = excluded.enabled""",
                         (user["id"], key, int(value)))
    return preferences(conn, user)


# ------------------------------------------------------------- alert wording

def _due_words(due: str, today: str) -> str:
    """'is due today', 'was due yesterday', 'is due on Fri, Dec 11' (like the bell)."""
    if not due:
        return "is due soon"
    try:
        day, base = date.fromisoformat(due), date.fromisoformat(today)
    except ValueError:
        return "is due " + due
    offset = (day - base).days
    named = {0: "today", 1: "tomorrow", -1: "yesterday"}.get(offset)
    when = named or "on " + _date_label(day, base)
    return ("was due " if offset < 0 else "is due ") + when


def _date_label(day: date, base: date) -> str:
    label = f"{day:%a}, {day:%b} {day.day}"
    return label if day.year == base.year else f"{label}, {day.year}"


def _watch_changes(detail: str, today: str) -> str:
    words = []
    for part in (detail or "").split(";"):
        if not part:
            continue
        field, _, value = part.partition(":")
        if field == "moved":
            words.append("moved to " + value)
        elif field == "assigned":
            words.append("assigned to " + value if value else "unassigned")
        elif field == "due":
            if value:
                try:
                    words.append("due " + _date_label(date.fromisoformat(value), date.fromisoformat(today)))
                except ValueError:
                    words.append("due " + value)
            else:
                words.append("due date removed")
        else:
            words.append(part)
    return ", ".join(words) or "updated"


def _ideas_words(detail: str) -> str:
    count = int(detail) if detail.isdigit() else 0
    return (f"You have {count} note{'' if count == 1 else 's'} you haven't touched in a month. "
            "Start one, park it, or let it go?")


def describe(item: dict, today: str) -> str:
    """One notification as a sentence: a Python twin of describe() in notifications.js."""
    kind = item.get("kind")
    detail = item.get("detail") or ""
    actor = item.get("actor_name") or item.get("actor") or "Someone"
    if item.get("actor_key"):
        actor += f" ({item['actor_key']})"
    card = "“" + (item.get("card_title") or "a deleted card") + "”"
    if kind == "certificate":
        notice, _, rest = detail.partition(" ")
        expires = rest.split(" ")[0] if rest else ""
        return (f"The HTTPS certificate expired on {expires}." if notice == "0"
                else f"The HTTPS certificate expires on {expires}.")
    if kind == "photos":   # detail: "<used>|<limit>" (collections.add_photo)
        used, _, limit = detail.partition("|")
        return f"Photos are nearly full: {used} of {limit} used."
    if kind == "reminder":
        return "Reminder: " + detail
    if kind == "ideas":
        return _ideas_words(detail)
    if kind == "note":   # detail: "done|<title>" or "removed|<title>" (dashboard.close_note)
        how, _, title = detail.partition("|")
        return f"{actor} marked your note “{title}” done" if how == "done" else f"{actor} removed your note “{title}”"
    if kind == "due":
        return f"{card} {_due_words(detail, today)}"
    if kind == "watch_added":
        return f"{actor} added you as a watcher on {card}"
    if kind == "watch":
        if detail == "commented":
            return f"{actor} commented on {card}"
        return f"{actor} changed {card}: {_watch_changes(detail, today)}"
    if kind == "epic_assigned":
        return f"{actor} made you the owner of the project “{item.get('epic_title') or 'a deleted project'}”"
    if kind == "automation" and detail == "fixed":
        return f"{actor} reports this fixed: {card}"
    verbs = {
        "mention": f"{actor} mentioned you on {card}",
        "comment": f"{actor} commented on your task {card}",
        "assigned": f"{actor} assigned you {card}",
        "moved": f"{actor} moved your task {card} to {detail or 'another column'}",
        "automation": f"{actor} flagged a {detail or 'new'} finding: {card}",
    }
    return verbs.get(kind, f"{actor} updated {card}")


def _notification(conn: sqlite3.Connection, notification_id: int) -> dict | None:
    row = conn.execute(
        """
        SELECT n.id, n.user_id, n.kind, n.card_id, n.epic_id, n.reminder_id, n.detail, n.created_at,
               a.username AS actor, a.name AS actor_name, n.actor_key, k.title AS card_title, k.deleted_at AS card_deleted,
               e.title AS epic_title, SUBSTR(c.body, 1, 160) AS excerpt
        FROM notifications n
        LEFT JOIN users a ON a.id = n.actor_id
        LEFT JOIN cards k ON k.id = n.card_id
        LEFT JOIN card_comments c ON c.id = n.comment_id
        LEFT JOIN epics e ON e.id = n.epic_id
        WHERE n.id = ?
        """, (notification_id,)).fetchone()
    return dict(row) if row else None


def payload(item: dict, hide_content: bool, badge: int) -> dict:
    if item.get("card_id"):
        tag = f"card-{item['card_id']}"
    elif item.get("reminder_id"):
        tag = f"reminder-{item['reminder_id']}"
    else:
        tag = f"n-{item['id']}"
    body = HIDDEN_BODY
    if not hide_content:
        body = describe(item, today_local())
        excerpt = " ".join((item.get("excerpt") or "").split())
        if excerpt:
            body += "\n" + (excerpt[:120].rstrip() + "…" if len(excerpt) > 120 else excerpt)
    return {"title": "", "body": body, "tag": tag,
            "url": f"/?notification={item['id']}", "badge": badge}


# ------------------------------------------------------------------- sending

def _claims(endpoint: str) -> dict:
    """A new claims dict for every request: signing must never see a reused one."""
    parts = urlsplit(endpoint)
    return {"sub": config.PUSH_CONTACT, "aud": f"{parts.scheme}://{parts.hostname}",
            "exp": int(_now().timestamp()) + VAPID_EXP}


def deliver(vapid, device, message: dict, ttl: int, urgency: str) -> push_endpoints.SendResult:
    """Encrypt `message` for one device and post it. No database access."""
    subscription = {"endpoint": device["endpoint"], "keys": {"p256dh": device["p256dh"], "auth": device["auth"]}}
    try:
        body = WebPusher(subscription).encode(json.dumps(message).encode(), "aes128gcm")["body"]
        headers = {
            **vapid.sign(_claims(device["endpoint"])),
            "TTL": str(max(0, int(ttl))),
            "Urgency": urgency,
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
        }
    except Exception as error:
        # Never reached the push service: bad keys stored for this device, or a
        # setting the signer refuses. Not retried; the log says which.
        logger.exception("Could not sign or encrypt a push for device %s", device["id"])
        return push_endpoints.SendResult(None, error=f"refused: could not sign or encrypt it ({error})"[:300])
    return push_endpoints.post(device["endpoint"], body, headers)


def queue(conn: sqlite3.Connection) -> int:
    """Turn new notifications into deliveries. Returns how many deliveries were made."""
    now = _now()
    cutoff = iso(now - timedelta(seconds=config.PUSH_TTL))
    stamp = iso(now)
    with database.transaction(conn):
        made = 0
        if enabled():
            # _WANTED_SQL is built from the constants above, never from input.
            made = conn.execute(
                f"""
                INSERT OR IGNORE INTO push_deliveries
                    (notification_id, subscription_id, status, attempts, next_attempt_at, created_at, updated_at)
                SELECT n.id, s.id, 'pending', 0, ?, ?, ?
                FROM notifications n
                JOIN users u ON u.id = n.user_id AND u.active = 1
                JOIN push_subscriptions s ON s.user_id = n.user_id AND s.created_at <= n.created_at
                WHERE n.push_queued_at IS NULL AND n.created_at >= ? AND {_WANTED_SQL}
                """, (stamp, stamp, stamp, cutoff)).rowcount
        conn.execute("UPDATE notifications SET push_queued_at = ? WHERE push_queued_at IS NULL", (stamp,))
    return made


def housekeeping(conn: sqlite3.Connection) -> None:
    """Expire what's too old, recover what a dead worker left 'sending', prune history."""
    now = _now()
    with database.transaction(conn):
        conn.execute(
            """UPDATE push_deliveries SET status = 'expired', updated_at = ?
               WHERE status IN ('pending', 'sending')
                 AND notification_id IN (SELECT id FROM notifications WHERE created_at < ?)""",
            (iso(now), iso(now - timedelta(seconds=config.PUSH_TTL))))
        conn.execute("UPDATE push_deliveries SET status = 'pending' WHERE status = 'sending' AND updated_at < ?",
                     (iso(now - STUCK_AFTER),))
        conn.execute("DELETE FROM push_deliveries WHERE status IN ('sent', 'failed', 'expired') AND updated_at < ?",
                     (iso(now - KEEP_FINISHED),))
        conn.execute("DELETE FROM rate_events WHERE at < ?", (iso(now - timedelta(days=1)),))


def claim(conn: sqlite3.Connection, limit: int = CLAIM_BATCH) -> list[dict]:
    """Mark up to `limit` due deliveries 'sending' and commit. Returns what to send."""
    stamp = iso(_now())
    with database.transaction(conn):
        rows = conn.execute(
            """
            SELECT d.id, d.notification_id, d.attempts, s.id AS subscription_id, s.user_id, s.endpoint,
                   s.p256dh, s.auth, s.hide_content, n.created_at AS notified_at
            FROM push_deliveries d
            JOIN push_subscriptions s ON s.id = d.subscription_id
            JOIN notifications n ON n.id = d.notification_id
            JOIN users u ON u.id = s.user_id AND u.active = 1
            WHERE d.status = 'pending' AND d.next_attempt_at <= ?
            ORDER BY d.next_attempt_at, d.id
            LIMIT ?
            """, (stamp, limit)).fetchall()
        for row in rows:
            conn.execute("UPDATE push_deliveries SET status = 'sending', updated_at = ? WHERE id = ?",
                         (stamp, row["id"]))
    return [dict(row) for row in rows]


def backoff(attempts: int, retry_after: float | None) -> float:
    """Seconds before the next try, after `attempts` failed ones."""
    delay = min(BACKOFF_CAP, BACKOFF_BASE * 2 ** max(0, attempts - 1) * random.uniform(0.8, 1.2))
    return max(delay, retry_after or 0)   # never sooner than the push service asked


def record(conn: sqlite3.Connection, job: dict, result: push_endpoints.SendResult) -> str:
    """Store how one send went. Returns the delivery's new status ('gone' if the device was removed)."""
    now = _now()
    stamp = iso(now)
    status = result.status
    gone = None
    with database.transaction(conn):
        if status is not None and 200 <= status < 300:
            conn.execute("UPDATE push_deliveries SET status = 'sent', attempts = attempts + 1, last_http_status = ?,"
                         " last_error = NULL, updated_at = ? WHERE id = ? AND status = 'sending'",
                         (status, stamp, job["id"]))
            conn.execute("UPDATE push_subscriptions SET last_success_at = ? WHERE id = ? AND user_id = ?",
                         (stamp, job["subscription_id"], job["user_id"]))
            return "sent"
        if status in (404, 410):
            # The browser unsubscribed or the subscription expired: forget the device,
            # unless it moved to someone else meanwhile (their own sends will find out).
            gone = _device_info(conn, job["subscription_id"])
            if not conn.execute("DELETE FROM push_subscriptions WHERE id = ? AND user_id = ?",
                                (job["subscription_id"], job["user_id"])).rowcount:
                gone = None
        else:
            new_status = _record_failure(conn, job, result, now, stamp)
    if status in (404, 410):
        if gone:
            log_device("push.device_remove", gone, GONE_REASON.format(status=status), user="system", via="push-worker")
        return "gone"
    if new_status == "failed":
        logger.warning("Push to device %s failed for good: %s %s", job["subscription_id"], status, result.error)
    return new_status


def _record_failure(conn, job: dict, result: push_endpoints.SendResult, now: datetime, stamp: str) -> str:
    """Inside record()'s transaction: schedule a retry, or give up. Returns the new status."""
    status = result.status
    attempts = job["attempts"] + 1
    temporary = status is None or status == 429 or status >= 500
    if result.error and result.error.startswith("refused:"):
        temporary = False
    if temporary and attempts < MAX_ATTEMPTS:
        new_status = "pending"
        next_at = iso(now + timedelta(seconds=backoff(attempts, result.retry_after)))
    else:
        new_status, next_at = "failed", stamp
    conn.execute(
        """UPDATE push_deliveries SET status = ?, attempts = ?, next_attempt_at = ?, last_http_status = ?,
                  last_error = ?, updated_at = ? WHERE id = ? AND status = 'sending'""",
        (new_status, attempts, next_at, status, (result.error or "")[:300] or None, stamp, job["id"]))
    conn.execute("UPDATE push_subscriptions SET last_failure_at = ? WHERE id = ? AND user_id = ?",
                 (stamp, job["subscription_id"], job["user_id"]))
    return new_status


def send_pending(conn: sqlite3.Connection, vapid=None, push_dir=None) -> dict:
    """Send what's due. Network requests happen with no transaction open."""
    counts = {"sent": 0, "pending": 0, "failed": 0, "gone": 0}
    if not enabled():
        return counts
    jobs = claim(conn)
    if not jobs:
        return counts
    vapid = vapid or push_keys.load(push_dir)
    badges: dict[int, int] = {}
    for job in jobs:
        assert not conn.in_transaction
        item = _notification(conn, job["notification_id"])
        if item is None or item.get("card_deleted"):
            # Gone, or about a card in the trash (the bell hides those too).
            outcome = record(conn, job, push_endpoints.SendResult(None, error="refused: notification hidden"))
            counts[outcome] = counts.get(outcome, 0) + 1
            continue
        # Re-read the device: since claim() it may have moved to someone else (that drops
        # this delivery), been removed, or re-subscribed with new keys.
        device = conn.execute(
            """SELECT s.user_id, s.endpoint, s.p256dh, s.auth, s.hide_content FROM push_deliveries d
               JOIN push_subscriptions s ON s.id = d.subscription_id WHERE d.id = ? AND d.status = 'sending'""",
            (job["id"],)).fetchone()
        if device is None or device["user_id"] != job["user_id"]:
            continue
        job.update(device)
        if job["user_id"] not in badges:
            badges[job["user_id"]] = comment_repo.unread_count(conn, job["user_id"])
        age = (_now() - parse_iso(job["notified_at"])).total_seconds()
        message = payload(item, bool(job["hide_content"]), badges[job["user_id"]])
        urgency = "high" if item["kind"] in URGENT_KINDS else "normal"
        result = deliver(vapid, job, message, config.PUSH_TTL - age, urgency)
        outcome = record(conn, job, result)
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def send_test(conn: sqlite3.Connection, device, push_dir=None) -> push_endpoints.SendResult:
    """A test alert to one device, right now (from the request; no transaction open)."""
    message = {"title": "", "body": "Test notification: this device will get your alerts.",
               "tag": "test", "url": "/", "badge": comment_repo.unread_count(conn, device["user_id"])}
    result = deliver(push_keys.load(push_dir), device, message, 300, "high")
    stamp = utcnow_iso()
    gone = None
    with database.transaction(conn):
        if result.status is not None and 200 <= result.status < 300:
            conn.execute("UPDATE push_subscriptions SET last_success_at = ? WHERE id = ?", (stamp, device["id"]))
        elif result.status in (404, 410):
            gone = _device_info(conn, device["id"])
            conn.execute("DELETE FROM push_subscriptions WHERE id = ?", (device["id"],))
        else:
            conn.execute("UPDATE push_subscriptions SET last_failure_at = ? WHERE id = ?", (stamp, device["id"]))
    if gone:
        log_device("push.device_remove", gone, GONE_REASON.format(status=result.status))
    return result
