"""Momentum: the cards you finished each day this week, and how that compares
with the same point last week. No streaks: a day off costs nothing.

A finished card counts for its owner, or, unowned, for whoever moved it to
Done (cards.completed_by). Weeks start on Monday in config.TIMEZONE. Read from
the accomplishments log, so trashed, archived and purged cards still count.
"""

import sqlite3
from datetime import datetime, timedelta
from typing import Optional

from homebase.common.clock import iso, now_local, parse_iso
from homebase.features.achievements import log_completions


def momentum(conn: sqlite3.Connection, user_id: int, now: Optional[datetime] = None) -> dict:
    now = now or now_local()
    monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    last_monday = monday - timedelta(days=7)
    same_point_last_week = now - timedelta(days=7)
    days = [0] * 7
    last_week = 0
    log_completions(conn)
    conn.commit()
    for row in conn.execute(
        "SELECT at FROM accomplishments WHERE kind = 'card' AND at >= ? AND user_id = ?",
        (iso(last_monday), user_id),
    ):
        moment = parse_iso(row["at"]).astimezone(now.tzinfo)
        if moment >= monday:
            days[moment.weekday()] += 1
        elif moment <= same_point_last_week:
            last_week += 1
    total = sum(days)
    return {
        "days": days,                      # Monday first
        "today": now.weekday(),
        "total": total,
        "last_week_so_far": last_week,
        # None when last week had nothing yet to compare with.
        "change_percent": round(100 * (total - last_week) / last_week) if last_week else None,
    }
