"""What the assistant can look up, and only look up: nothing here changes anything.

Every lookup takes the signed-in person and returns what they could open
themselves. Homebase does the counting, dates and order; the AI only words it.

Each returns {"data": for the AI, "items": [{"kind", "id", "title"}] the answer may
link to, "label": what was looked up, "at": when a report was made, or None for now}.
"""

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Optional

from homebase import config
from homebase.common.clock import iso, now_local, parse_iso
from homebase.features import automation, comments, integrations, playbooks, weather, workflow
from homebase.features import cards as card_repo
from homebase.features import epics as epic_repo
from homebase.features import ideas as idea_repo
from homebase.features import reminders as reminder_repo
from homebase.features.achievements import log_completions
from homebase.features.my_day import my_day

LIST_MAX = 25              # per list: a local AI has little room
TEXT_MAX = 1500            # a description or note
STILL_DAYS = 30            # an open task or note unchanged this long has been put off
OLD_REPORT = timedelta(hours=26)   # a daily report, with two hours to spare
AHEAD = ("tomorrow", "this_week", "next_week", "next_7_days", "next_30_days")
FOUND_MAX = 8              # search results of each kind
PERIODS = ("today", "this_week", "last_week", "this_month", "last_month", "last_30_days")


def _age(moment: datetime) -> str:
    seconds = max(0, (datetime.now(timezone.utc) - moment).total_seconds())
    for size, word in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            count = int(seconds // size)
            return f"{count} {word}{'s' if count != 1 else ''} ago"
    return "just now"


def _when(stamp: Optional[str]) -> Optional[str]:
    """A stored moment in the house's own time, with its age worked out."""
    if not stamp:
        return None
    moment = parse_iso(stamp)
    return f"{moment.astimezone(now_local().tzinfo):%Y-%m-%d %H:%M} ({_age(moment)})"


def _short(items: list) -> dict:
    """The first LIST_MAX, and the true count."""
    return {"count": len(items), "items": items[:LIST_MAX], **({"not_shown": len(items) - LIST_MAX} if len(items) > LIST_MAX else {})}


def _links(kind: str, rows: list[dict]) -> list[dict]:
    return [{"kind": kind, "id": row["id"], "title": row["title"]} for row in rows[:LIST_MAX]]


def _waiting_finding(card: dict) -> bool:
    """Still in the Automation inbox: nobody accepted or dismissed it."""
    return bool(card["automation_source"]) and not card["automation_reviewed_at"] and not card["automation_dismissed_at"]


def _task(card: dict, today: str) -> dict:
    late = (datetime.fromisoformat(today) - datetime.fromisoformat(card["due_date"])).days if card["due_date"] else 0
    return {"title": card["title"], "status": workflow.label_for(card["status"]), "priority": card["priority"], "due": card["due_date"],
            **({"days_overdue": late} if late > 0 else {}), "project": card["epic_title"]}


def _open_cards(conn: sqlite3.Connection) -> list[dict]:
    return [card for card in card_repo.list_cards(conn) if card["status"] != workflow.done_status()]


def day(conn: sqlite3.Connection, user) -> dict:
    counts = my_day(conn, user["id"])
    today = counts["date"]
    cards = _open_cards(conn)
    mine = [card for card in cards if card["owner_id"] == user["id"] and not _waiting_finding(card)]
    due = sorted((c for c in mine if c["due_date"] and c["due_date"] <= today), key=lambda c: c["due_date"])
    started = [c for c in mine if c["status"] == workflow.STARTED_STATUS and c not in due]
    decisions = [card for card in cards if _waiting_finding(card)]
    reminders = [r for r in reminder_repo.list_for(conn, user["id"]) if r["remind_on"] <= today]
    return {"label": "Your day", "at": None, "items": _links("card", due) + _links("card", started) + _links("card", decisions), "data": {
        "today": f"{now_local():%A} {today}", "finished_today": counts["completed"],
        "my_tasks_due_today_or_overdue": _short([_task(c, today) for c in due]),
        "my_other_tasks_in_progress": _short([_task(c, today) for c in started]),
        "my_reminders_due": _short([{"title": r["title"], "date": r["remind_on"]} for r in reminders]),
        "alerts_waiting_for_a_decision": _short([{"title": c["title"], "severity": c["automation_severity"]} for c in decisions])}}


def _period(name: str) -> tuple[datetime, datetime]:
    """Its first moment, and the first one after it, in the house's time. Weeks start on Monday."""
    now = now_local()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today + timedelta(days=1)
    monday, first = today - timedelta(days=today.weekday()), today.replace(day=1)
    return {"today": (today, tomorrow), "this_week": (monday, tomorrow), "last_week": (monday - timedelta(days=7), monday),
            "this_month": (first, tomorrow), "last_month": ((first - timedelta(days=1)).replace(day=1), first),
            "last_30_days": (today - timedelta(days=29), tomorrow)}[name]


def accomplished(conn: sqlite3.Connection, user, period: str) -> dict:
    start, end = _period(period)
    log_completions(conn)
    conn.commit()
    done: dict[str, list] = {"card": [], "epic": [], "idea": []}
    links = []
    for row in conn.execute(
            "SELECT a.kind, a.ref_id, a.at, COALESCE(c.title, e.title, i.title) AS title, c.deleted_at FROM accomplishments a "
            "LEFT JOIN cards c ON a.kind = 'card' AND c.id = a.ref_id LEFT JOIN epics e ON a.kind = 'epic' AND e.id = a.ref_id "
            "LEFT JOIN ideas i ON a.kind = 'idea' AND i.id = a.ref_id AND i.created_by = a.user_id "
            "WHERE a.user_id = ? AND a.at >= ? AND a.at < ? ORDER BY a.at DESC", (user["id"], iso(start), iso(end))):
        done[row["kind"]].append({"title": row["title"] or "(deleted since)",
                                  "day": f"{parse_iso(row['at']).astimezone(start.tzinfo):%A %Y-%m-%d}"})
        if row["kind"] != "idea" and row["title"] and not row["deleted_at"]:
            links.append({"kind": row["kind"], "id": row["ref_id"], "title": row["title"]})
    first, last = start.date().isoformat(), (end - timedelta(days=1)).date().isoformat()
    return {"label": "Finished " + period.replace("_", " "), "at": None, "items": links[:LIST_MAX], "data": {
        "first_day": first, "last_day": last, "tasks_finished": _short(done["card"]),
        "projects_finished": _short(done["epic"]), "notes_turned_into_tasks": _short(done["idea"])}}


def put_off(conn: sqlite3.Connection, user) -> dict:
    today = now_local().date().isoformat()
    cutoff = iso(datetime.now(timezone.utc) - timedelta(days=STILL_DAYS))
    mine = [card for card in _open_cards(conn) if card["owner_id"] == user["id"] and not _waiting_finding(card)]
    overdue = sorted((c for c in mine if c["due_date"] and c["due_date"] < today), key=lambda c: c["due_date"])
    still = sorted((c for c in mine if c["updated_at"] < cutoff and c not in overdue), key=lambda c: c["updated_at"])
    notes = sorted((n for n in idea_repo.list_ideas(conn, user["id"], "mine") if n["status"] == "open" and n["updated_at"] < cutoff),
                   key=lambda n: n["updated_at"])
    reminders = [r for r in reminder_repo.list_for(conn, user["id"]) if r["remind_on"] < today]
    return {"label": "What you put off", "at": None, "items": _links("card", overdue) + _links("card", still) + _links("idea", notes), "data": {
        "meaning": f"Overdue, or open and unchanged for {STILL_DAYS} days or more. Longest first.",
        "overdue_tasks": _short([_task(c, today) for c in overdue]),
        "unchanged_tasks": _short([{**_task(c, today), "last_change": _when(c["updated_at"])} for c in still]),
        "overdue_reminders": _short([{"title": r["title"], "date": r["remind_on"]} for r in reminders]),
        "forgotten_notes": _short([{"title": n["title"], "last_change": _when(n["updated_at"])} for n in notes])}}


def _ahead(name: str) -> tuple[str, str]:
    """Its first and last day. Weeks end on Sunday; "this week" is what's left of it, today included."""
    today = now_local().date()
    sunday = today + timedelta(days=6 - today.weekday())
    first, last = {"tomorrow": (1, 1), "next_7_days": (0, 7), "next_30_days": (0, 30)}.get(name, (0, 0))
    span = {"this_week": (today, sunday), "next_week": (sunday + timedelta(days=1), sunday + timedelta(days=7))}.get(
        name, (today + timedelta(days=first), today + timedelta(days=last)))
    return span[0].isoformat(), span[1].isoformat()


def _day(date: str) -> str:
    return f"{datetime.fromisoformat(date):%A} {date}"


def coming_up(conn: sqlite3.Connection, user, period: str) -> dict:
    first, last = _ahead(period)
    today = now_local().date().isoformat()
    cards = sorted((c for c in _open_cards(conn) if c["due_date"] and first <= c["due_date"] <= last and not _waiting_finding(c)),
                   key=lambda c: c["due_date"])
    mine = [c for c in cards if c["owner_id"] == user["id"]]
    others = [c for c in cards if c["owner_id"] != user["id"]]
    reminders = [r for r in reminder_repo.list_for(conn, user["id"]) if first <= r["remind_on"] <= last]
    projects = [e for e in epic_repo.list_epics(conn) if e["status"] == "open" and e["due_date"] and first <= e["due_date"] <= last]
    return {"label": "Coming up " + period.replace("_", " "), "at": None,
            "items": _links("card", mine) + _links("card", others) + _links("epic", projects), "data": {
                "first_day": _day(first), "last_day": _day(last),
                "my_tasks_due": _short([{**_task(c, today), "due": _day(c["due_date"])} for c in mine]),
                "my_reminders": _short([{"title": r["title"], "date": _day(r["remind_on"]), "repeats": r["repeat"]} for r in reminders]),
                "other_tasks_due": _short([{**_task(c, today), "due": _day(c["due_date"]), "owner": c["owner_name"] or "nobody"} for c in others]),
                "projects_due": _short([{"title": e["title"], "due": _day(e["due_date"])} for e in projects])}}


def search(conn: sqlite3.Connection, user, text: str) -> dict:
    """Tasks (put away ones too), projects, comments, and the notes and reminders this person may see."""
    # A plural finds its singular. Matching is by part of a word, so the other way round works by itself.
    words = {word[:-1] if len(word) > 3 and word.endswith("s") else word
             for word in "".join(c if c.isalnum() else " " for c in text.casefold()).split() if len(word) > 2}

    def best(rows: list[dict], *fields: str) -> list[dict]:
        """Those with the most of the words; in the title counts first, then the newest."""
        scored = []
        for row in rows:
            title, rest = (row[fields[0]] or "").casefold(), " ".join(row[f] or "" for f in fields).casefold()
            hits = sum(word in rest for word in words)
            if hits:
                scored.append((hits, sum(word in title for word in words), row["updated_at"], row))
        most = max((s[0] for s in scored), default=0)
        return [s[3] for s in sorted((s for s in scored if s[0] == most), key=lambda s: s[1:3], reverse=True)]

    def excerpt(value: Optional[str]) -> str:
        """The part around the first word found."""
        value = value or ""
        at = min((i for i in (value.casefold().find(word) for word in words) if i >= 0), default=0)
        return value[max(0, at - 100):at + 300]

    today = now_local().date().isoformat()
    tasks = best([dict(row) for row in conn.execute(card_repo.CARD_SELECT + " WHERE cards.deleted_at IS NULL")],
                 "title", "description", "category", "epic_title")
    projects = best(epic_repo.list_epics(conn) + epic_repo.list_archived(conn), "title", "description")
    notes = best(idea_repo.list_ideas(conn, user["id"]), "title", "notes", "category")
    reminders = best([{**r, "updated_at": r["remind_on"]} for r in reminder_repo.list_for(conn, user["id"])], "title", "note")
    said = best([dict(row) for row in conn.execute(
        "SELECT cc.body, cc.created_at AS updated_at, c.id, c.title, COALESCE(NULLIF(u.name, ''), u.username) AS by FROM card_comments cc "
        "JOIN cards c ON c.id = cc.card_id JOIN users u ON u.id = cc.user_id WHERE c.deleted_at IS NULL")], "body")

    def few(rows: list[dict], shape) -> dict:
        return {"count": len(rows), "items": [shape(row) for row in rows[:FOUND_MAX]],
                **({"not_shown": len(rows) - FOUND_MAX} if len(rows) > FOUND_MAX else {})}
    return {"label": f"Search for “{text[:60]}”", "at": None,
            "items": _links("card", tasks[:FOUND_MAX]) + _links("epic", projects[:FOUND_MAX]) + _links("idea", notes[:FOUND_MAX])
            + _links("card", said[:FOUND_MAX]), "data": {
                "projects": few(projects, lambda e: {"title": e["title"], "status": "archived" if e["archived_at"] else e["status"], "due": e["due_date"],
                                                     "tasks_done": e["done_count"], "tasks_total": e["card_count"], "text": excerpt(e["description"]),
                                                     "open_tasks": [c["title"] for c in _open_cards(conn) if c["epic_id"] == e["id"]][:FOUND_MAX]}),
                "tasks": few(tasks, lambda c: {**_task(c, today), "owner": c["owner_name"], "put_away": bool(c["archived_at"]),
                                               "last_change": _when(c["updated_at"]), "text": excerpt(c["description"])}),
                "notes": few(notes, lambda n: {"title": n["title"], "status": n["status"], "last_change": _when(n["updated_at"]), "text": excerpt(n["notes"])}),
                "comments": few(said, lambda c: {"on_task": c["title"], "by": c["by"], "at": _when(c["updated_at"]), "text": excerpt(c["body"])}),
                "my_reminders": few(reminders, lambda r: {"title": r["title"], "date": _day(r["remind_on"]), "text": excerpt(r["note"])})}}


# Open-Meteo's weather codes, each from its number on. Like core/sky.js.
SKIES = ((0, "clear"), (1, "mostly clear"), (2, "partly cloudy"), (3, "cloudy"), (45, "fog"), (51, "drizzle"), (61, "rain"),
         (71, "snow"), (80, "showers"), (85, "snow showers"), (95, "thunderstorms"))


def forecast(conn: sqlite3.Connection) -> dict:
    """The house's weather, as Home shows it."""
    found = weather.current(conn, config.CHECKS_DIR)
    place, reading = found["place"], found["reading"]
    if not reading:
        return {"label": "Weather", "at": None, "items": [], "data": {
            "error": "The forecast hasn't come in yet." if place else "No town is set. An admin sets it in the Weather box on Home."}}
    made = iso(datetime.fromtimestamp(reading["fetched_at"], timezone.utc))
    today = now_local().date().isoformat()
    days = [day for day in reading["days"] if day["date"] >= today]

    def sky(code: int) -> str:
        return [words for start, words in SKIES if code >= start][-1]
    return {"label": "Weather", "at": made, "items": [], "data": {
        "place": place["name"], "units": place["units"], "forecast_made": _when(made),
        "now": {"temperature": reading["temperature"], "sky": sky(reading["code"])},
        "days": [{"day": _day(day["date"]), "sky": sky(day["code"]), "high": day["high"], "low": day["low"],
                  "chance_of_rain_or_snow_percent": day["rain"]} for day in days],
        "not_known": "any day that is not in the list"}}


# ------------------------------------------------------------------- systems (admins only)

STATES = {"ok": "healthy", "warning": "works, but has alerts (yellow)", "critical": "critical (red)",
          "silent": "stopped reporting, so its health is unknown", "waiting": "has not reported yet", "paused": "paused"}


def _name(system: dict) -> str:
    """As the Systems page titles it (title() in systems.js), since links and Ask AI use it."""
    if (system["integration"] or {}).get("reports"):
        return system["system"]
    return f"{system['system']} {system['address']}".strip()


def _all_systems(conn: sqlite3.Connection) -> list[dict]:
    return integrations.with_systems(conn, automation.list_systems(conn))


def _health(system: dict) -> dict:
    it = system["integration"] or {}
    return {"name": _name(system), "state": STATES[system["state"]], "last_report": _when(system["reported_at"]),
            "alerts": [{"title": f["title"], "severity": f["severity"], "since": _when(f["first_seen"])} for f in system["findings"][:LIST_MAX]],
            **({"connection_problem": it["error"]} if it.get("error") else {})}


def _oldest(stamps) -> Optional[str]:
    return min((stamp for stamp in stamps if stamp), default=None)


def systems(conn: sqlite3.Connection) -> dict:
    found = _all_systems(conn)
    found.sort(key=lambda s: ("critical", "silent", "warning", "waiting", "paused", "ok").index(s["state"]))
    return {"label": "Systems", "at": _oldest(s["reported_at"] for s in found[:LIST_MAX]),
            "items": [{"kind": "system", "id": _name(s), "title": _name(s)} for s in found[:LIST_MAX]]
            + [{"kind": "card", "id": f["card_id"], "title": f["title"]} for s in found[:LIST_MAX] for f in s["findings"]],
            "data": {"systems": _short([_health(s) for s in found])}}


def _is_old(stamp: str) -> bool:
    return datetime.now(timezone.utc) - parse_iso(stamp) > OLD_REPORT


def _from_seconds(seconds: int) -> Optional[str]:
    return _when(iso(datetime.fromtimestamp(seconds, timezone.utc))) if seconds else None


def patching(conn: sqlite3.Connection, only: Optional[dict] = None) -> dict:
    """Waiting updates, and what stands in the way of installing them. Worked out here, so an
    answer never rests on the AI noticing that something is missing."""
    found = [s for s in _all_systems(conn) if s["integration"] and "runs" in s["integration"]
             and (only is None or s["integration"]["id"] == only["integration"]["id"])]
    servers, problems, unknown, guests, stamps = {}, [], [], [], []
    for system in found:
        runs = system["integration"]["runs"]
        for host, seen in system["integration"]["updates"].items():
            servers[host] = {"server": host, "security_updates": len(seen["security"]), "other_updates": len(seen["other"]),
                             "needs_restart": seen["reboot"], "checked": _when(seen["seen_at"])}
            stamps.append(seen["seen_at"])
            if _is_old(seen["seen_at"]):
                problems.append(f"The update check of {host} is old: {_when(seen['seen_at'])}.")
        for run in runs:
            bad = [host for host, entry in run["hosts"].items() if entry["result"] != "ok"]
            if bad and not run["check"]:
                problems.append(f"Playbook {run['playbook']} failed on or couldn't reach {', '.join(sorted(bad)[:LIST_MAX])}.")
            if run["late"]:
                problems.append(f"Playbook {run['playbook']} did not run when it should have.")
        newest = next((run for run in runs if run["proxmox"]), None)
        if newest is None:
            continue
        report = newest["proxmox"]
        stamps.append(newest["ran_at"])
        if _is_old(newest["ran_at"]):
            problems.append(f"The Proxmox report is old: {_when(newest['ran_at'])}.")
        for pool in report["storage"]:
            if not pool["active"]:
                problems.append(f"Storage {pool['storage']} on {pool['node']} is not active.")
            elif pool["total"] and pool["total"] - pool["used"] < playbooks.STORAGE_MIN_FREE * pool["total"]:
                free = 100 * (pool["total"] - pool["used"]) // pool["total"]
                problems.append(f"Storage {pool['storage']} on {pool['node']} has only {free}% free.")
        problems += [f"The last backup job on {job['node']} failed: {job['status']}." for job in report["backup_jobs"] if not job["ok"]]
        if not report["backup_jobs"]:
            unknown.append("No backup job has been reported.")
        for guest in report["guests"]:
            guests.append({"guest": guest["name"] or str(guest["vmid"]), "status": guest["status"],
                           "newest_snapshot": _from_seconds(max(guest["snapshots"].values(), default=0)),
                           "last_backup": _from_seconds(guest["last_backup"] or 0)})
        bare = [g["guest"] for g in guests if not g["last_backup"]]
        if bare:
            problems.append(f"No backup is known for: {', '.join(bare[:LIST_MAX])}.")
    if not found:
        unknown.append("No Ansible server is connected, so nothing reports waiting updates.")
    elif not servers:
        unknown.append("No playbook has reported waiting updates.")
    if found and not guests:
        unknown.append("There is no Proxmox report: storage, snapshots and backups are not known.")
    unknown.append("Whether anyone is using the servers, and whether the updates themselves are safe, is not something Homebase can see.")
    order = sorted(servers.values(), key=lambda s: (-s["security_updates"], not s["needs_restart"], -s["other_updates"], s["server"]))
    need = [s for s in order if s["security_updates"] or s["other_updates"] or s["needs_restart"]]
    return {"label": "Updates and patching checks", "at": _oldest(stamps),
            "items": [{"kind": "system", "id": _name(s), "title": _name(s)} for s in found], "data": {
                "servers_checked": len(servers), "servers_that_need_something": _short(need),
                "problems_found": _short(problems), "not_known": unknown, "guests": _short(guests)}}


# ------------------------------------------------------------------- the item someone pressed Ask AI on

def about(conn: sqlite3.Connection, user, kind: str, ref) -> Optional[dict]:
    """A task, project or system, or None if it's gone or not theirs to see."""
    today = now_local().date().isoformat()
    if kind == "card" and isinstance(ref, int):
        card = card_repo.get_card(conn, ref)
        if card is None:
            return None
        said = comments.list_comments(conn, ref)
        return {"label": card["title"], "at": None, "items": _links("card", [card]), "data": {"task": {
            **_task(card, today), "description": card["description"][:TEXT_MAX], "owner": card["owner_name"],
            "started": card["start_date"], "created": _when(card["created_at"]), "last_change": _when(card["updated_at"]),
            "latest_comments": [{"by": c["name"] or c["username"], "at": _when(c["created_at"]), "text": c["body"][:500]} for c in said[-10:]]}}}
    if kind == "epic" and isinstance(ref, int):
        epic = epic_repo.get_epic(conn, ref)
        if epic is None:
            return None
        cards = [card for card in card_repo.list_cards(conn) if card["epic_id"] == ref]
        return {"label": epic["title"], "at": None, "items": _links("epic", [epic]) + _links("card", cards), "data": {"project": {
            "title": epic["title"], "description": (epic["description"] or "")[:TEXT_MAX], "status": epic["status"],
            "start": epic["start_date"], "due": epic["due_date"], "today": today,
            "tasks_done": epic["done_count"], "tasks_total": epic["card_count"],
            "tasks_on_the_board": _short([{**_task(c, today), "owner": c["owner_name"]} for c in cards])}}}
    if kind == "system" and user["role"] == "admin":
        system = next((s for s in _all_systems(conn) if _name(s) == ref), None)
        if system is None:
            return None
        facts = [{"reported": _when(c["reported_at"]), "facts": c["facts"][:LIST_MAX]} for c in system["checks"] if c["facts"]]
        found = {"label": _name(system), "at": system["reported_at"] or None,
                 "items": [{"kind": "card", "id": f["card_id"], "title": f["title"]} for f in system["findings"]],
                 "data": {"system": {**_health(system), "facts": facts}}}
        if system["integration"] and "runs" in system["integration"]:
            checks = patching(conn, system)
            found["data"]["patching"], found["at"] = checks["data"], checks["at"] or found["at"]
        return found
    return None


def alert_details(conn: sqlite3.Connection) -> dict:
    """What may show that alerts share a cause: each one's text and first moment, and the step at which playbooks failed."""
    alerts, failures = [], []
    for system in _all_systems(conn):
        for finding in system["findings"]:
            card = card_repo.get_card(conn, finding["card_id"])
            alerts.append({"title": finding["title"], "on": _name(system), "since": _when(finding["first_seen"]),
                           "text": ((card or {}).get("description") or "")[:400]})
        for run in (system["integration"] or {}).get("runs", []):
            for host, entry in run["hosts"].items():
                if entry["result"] != "ok" and not run["check"]:
                    failures.append({"playbook": run["playbook"], "server": host, "result": entry["result"],
                                     "failed_step": entry["task"] or None, "ran": _when(run["ran_at"])})
    return {"open_alerts": _short(alerts), "playbook_failures": _short(failures)}
