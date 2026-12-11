"""Hidden achievements: each person's own, shown as "???" until found.

Worked out from what Homebase already stores whenever someone asks
(GET /api/achievements), then kept in user_achievements with the moment they
were found, so one never disappears when a card is reopened later. A finished
card counts as Momentum counts it: for its owner, else whoever moved it to
Done. Times are in config.TIMEZONE. Cards that were already Done before
completion times were recorded carry an estimate (their last change), so the
time-of-day ones can be found by an old card.

To add one: a new entry in ACHIEVEMENTS. Its key must never change (it is stored).
"""

import sqlite3
from collections import Counter
from datetime import date, timedelta

from homebase.common.clock import now_local, parse_iso, utcnow_iso
from homebase.features import epics as epic_repo

# key, name, what earns it, test on the facts (see _facts)
ACHIEVEMENTS = (
    ("first_card", "First of many", "Finish your first card.", lambda f: len(f["done"]) >= 1),
    ("ten_cards", "Double digits", "Finish 10 cards.", lambda f: len(f["done"]) >= 10),
    ("hundred_cards", "Centurion", "Finish 100 cards.", lambda f: len(f["done"]) >= 100),
    ("big_day", "On fire", "Finish 5 cards in one day.", lambda f: max(Counter(d["day"] for d in f["done"]).values(), default=0) >= 5),
    ("right_on_time", "Right on time", "Finish a card on the day it's due.", lambda f: any(d["due"] == d["day"] for d in f["done"])),
    ("better_late", "Better late than never", "Finish a card 3 or more days after it was due.",
     lambda f: any(d["due"] and (d["day"] - d["due"]).days >= 3 for d in f["done"])),
    ("slow_burn", "Slow burn", "Finish a card a month or more after it was made.",
     lambda f: any((d["at"] - d["made"]).days >= 30 for d in f["done"])),
    ("early_bird", "Early bird", "Finish a card between 4 and 7 in the morning.", lambda f: any(4 <= d["at"].hour < 7 for d in f["done"])),
    ("night_owl", "Night owl", "Finish a card between 11 at night and 4 in the morning.",
     lambda f: any(d["at"].hour >= 23 or d["at"].hour < 4 for d in f["done"])),
    ("weekend_warrior", "Weekend warrior", "Finish a card on a Saturday or Sunday.", lambda f: any(d["day"].weekday() >= 5 for d in f["done"])),
    ("momentum_builder", "Momentum builder", "Finish more cards in a week than the week before.", lambda f: _beat_a_week(f["done"])),
    ("idea_card_done", "Big Brain", "Finish a card that started as an idea.", lambda f: any(d["from_idea"] for d in f["done"])),
    ("first_epic", "Epic", "Finish the last card of an epic.", lambda f: f["epics"] >= 1),
    ("idea_to_action", "From idea to action", "Start one of your ideas.", lambda f: f["ideas_started"] >= 1),
)


def _beat_a_week(done: list) -> bool:
    weeks = Counter(d["day"] - timedelta(days=d["day"].weekday()) for d in done)   # by Monday
    return any(count > weeks[monday - timedelta(days=7)] >= 1 for monday, count in weeks.items())


def _facts(conn: sqlite3.Connection, user_id: int) -> dict:
    zone = now_local().tzinfo
    done = []
    for row in conn.execute(
        "SELECT completed_at, created_at, due_date, "
        "id IN (SELECT card_id FROM ideas WHERE card_id IS NOT NULL) AS from_idea FROM cards "
        "WHERE deleted_at IS NULL AND completed_at IS NOT NULL AND COALESCE(owner_id, completed_by) = ?",
        (user_id,),
    ):
        at = parse_iso(row["completed_at"]).astimezone(zone)
        done.append({
            "at": at,
            "day": at.date(),
            "made": parse_iso(row["created_at"]).astimezone(zone),
            "due": date.fromisoformat(row["due_date"]) if row["due_date"] else None,
            "from_idea": bool(row["from_idea"]),
        })
    epics = sum(1 for epic in epic_repo.list_accomplished(conn) if epic["finished_by"] == user_id)
    ideas_started = conn.execute(
        "SELECT COUNT(*) FROM ideas WHERE created_by = ? AND status = 'started'", (user_id,)).fetchone()[0]
    return {"done": done, "epics": epics, "ideas_started": ideas_started}


def check(conn: sqlite3.Connection, user_id: int) -> dict:
    """Record any newly found, then all of them: found ones in full, the rest hidden.
    `new` lists the keys found just now (the page announces them); `completed`
    counts your finished cards and epics and started ideas (the Hall's medals)."""
    found = {row["key"]: row["unlocked_at"] for row in conn.execute(
        "SELECT key, unlocked_at FROM user_achievements WHERE user_id = ?", (user_id,))}
    facts = _facts(conn, user_id)
    new = [key for key, _name, _how, test in ACHIEVEMENTS if key not in found and test(facts)]
    if new:
        now = utcnow_iso()
        conn.executemany("INSERT OR IGNORE INTO user_achievements (user_id, key, unlocked_at) VALUES (?, ?, ?)",
                         [(user_id, key, now) for key in new])
        conn.commit()
        found.update({key: now for key in new})
    items = [
        {"key": key, "name": name, "description": how, "unlocked_at": found[key]} if key in found
        else {"key": None, "hidden": True}   # nothing about it until it's found
        for key, name, how, _test in ACHIEVEMENTS
    ]
    items.sort(key=lambda item: item.get("unlocked_at") is None)   # found ones first, in list order
    return {"achievements": items, "found": len(found), "total": len(ACHIEVEMENTS), "new": new,
            "completed": {"cards": len(facts["done"]), "epics": facts["epics"], "ideas": facts["ideas_started"]}}
