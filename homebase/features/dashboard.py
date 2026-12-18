"""A dashboard account: a shared screen, such as the kitchen tablet, showing the household.

It isn't a person. It reads only what this module gives it and the weather (auth.DASHBOARD_ENDPOINTS
lists every endpoint it may call), never anything private: no reminders, no ideas, no findings' details,
no addresses. It can't own, watch or be @mentioned (people lookups skip role 'dashboard').
Read-only for now: ticking a task off here would need a "who are you?" tap, so the right person gets
the credit.
"""

import sqlite3
from datetime import datetime, timedelta
from typing import Optional

from homebase.common.clock import now_local
from homebase.features import automation, integrations, workflow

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


def systems_summary(conn: sqlite3.Connection) -> dict:
    """How many watched systems are in each state, and the names (not addresses) of those with a problem."""
    systems = integrations.with_systems(conn, automation.list_systems(conn))
    counts: dict = {}
    for system in systems:
        counts[system["state"]] = counts.get(system["state"], 0) + 1
    trouble = sorted({s["system"] for s in systems if s["state"] in ("critical", "silent")})
    return {"counts": counts, "trouble": trouble}


def show(conn: sqlite3.Connection, now: Optional[datetime] = None) -> dict:
    return {"today": today_for_everyone(conn, now), "systems": systems_summary(conn)}


