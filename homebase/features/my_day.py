"""My day (Home): how much of today's work one person has done.

Today is the server's, in config.TIMEZONE, for every number here: what's due, and which
cards and reminders were finished. Pages and other clients show these numbers as they
are, so a browser in another time zone can't count half of them for another day.

Today's tasks are their cards in progress (whenever they're due), their cards and
reminders due today or overdue, and what they finished today. A finding still waiting in
the Automation inbox isn't a task yet.
"""

import sqlite3
from datetime import datetime, timedelta
from typing import Optional

from homebase.common.clock import iso, now_local
from homebase.features import workflow
from homebase.features.momentum import momentum


def my_day(conn: sqlite3.Connection, user_id: int, now: Optional[datetime] = None) -> dict:
    now = now or now_local()
    today = now.date().isoformat()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    waiting, done = workflow.ordered_statuses()[0], workflow.done_status()
    cards = conn.execute(
        """
        SELECT COALESCE(SUM(k.status != :waiting), 0) AS started,
               COALESCE(SUM(k.status = :waiting AND k.due_date <= :today), 0) AS due
        FROM cards k LEFT JOIN automation_findings af ON af.card_id = k.id
        WHERE k.owner_id = :user AND k.status != :done AND k.deleted_at IS NULL AND k.archived_at IS NULL
          AND (af.card_id IS NULL OR af.reviewed_at IS NOT NULL OR af.dismissed_at IS NOT NULL)
        """, {"waiting": waiting, "done": done, "today": today, "user": user_id}).fetchone()
    reminders = conn.execute(
        """
        SELECT COALESCE(SUM(done_at IS NULL AND remind_on <= :today), 0) AS due,
               COALESCE(SUM(COALESCE(done_at, last_done_at) >= :start AND COALESCE(done_at, last_done_at) < :end), 0) AS finished
        FROM reminders WHERE user_id = :user
        """, {"today": today, "start": iso(midnight), "end": iso(midnight + timedelta(days=1)), "user": user_id}).fetchone()
    completed = momentum(conn, user_id, now)["days"][now.weekday()] + reminders["finished"]
    remaining = cards["started"] + cards["due"] + reminders["due"]
    total = completed + remaining
    return {
        "date": today,
        "timezone": str(now.tzinfo),
        "total": total,
        "in_progress": cards["started"],
        "completed": completed,
        "remaining": remaining,
        "completion_percent": 100 * completed // total if total else 0,   # rounded down: 100 means finished
    }
