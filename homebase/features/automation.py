"""Automated findings: scanners report what they see, the board keeps one card per issue.

A background job (e.g. the weekly Ansible scan plus a local AI) sends the whole
set of findings from one run to POST /api/automation/report. Each finding has
a stable `fingerprint` (e.g. "pve2:disk_usage:/var") that identifies the issue
across runs, scoped by the report's `source` (e.g. "ansible"). For each one:

- new fingerprint            -> create a card (lands in the Automation tab)
- card still open            -> refresh title, description and priority. Before a
                                title or description is overwritten, the previous
                                values are kept in a comment, so the card holds a
                                running history until it's closed; a comment is
                                also added for a severity change or the issue
                                coming back, plus a reminder every `remind_after_days`
- card in Done, seen again   -> move it back to the first column, back into
                                the Automation tab, with a comment (and the kept
                                previous state, if its title or description changed)
- dismissed, or in the trash -> leave it alone (suppressed)

A `complete` report (the default) is the full picture for its source, so an
open card whose fingerprint is missing gets one "not detected" comment. It
stays open, so the person decides whether it's really fixed, unless the report
says `close_fixed`: then the card moves to Done and its people are told.

A source that sends `expect_within` (minutes) promises to keep reporting. When
it goes quiet for longer, flag_silent (run by the background worker) adds a
"has stopped reporting" card; its next report closes that card.

A source that sends `system` (the tool it watches, like "Pi-hole") and maybe its
`address` puts that tool on the Systems page, healthy ones included, with the
`facts` of its latest report. Several sources can watch one system (the same
name and address); see list_systems.

New cards wait in the Automation tab (`reviewed_at` is NULL) until someone
accepts them onto the board or dismisses them.

Ownership: a new card is owned by the account that reported it (the AI), so
background updates don't ring anyone's bell. The report's `owner` is still
told on the bell about what needs a look: a new finding, a card reopening, and
the reminders. Accepting the card hands it to the person who accepted it;
from then on its comments ring their bell like any card they own.

All SQL for findings lives here, like cards.py.
"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from homebase import database
from homebase.common.clock import iso, parse_iso, utcnow_iso
from homebase.common.errors import ValidationError
from homebase.common.validation import validate_date, validate_description, validate_owner, validate_title
from homebase.features import activity, workflow
from homebase.features import cards as card_repo
from homebase.features import categories as category_repo
from homebase.features import comments as comment_repo

SEVERITIES = ("critical", "high", "medium", "low")
# Card priority for each severity (cards only have low/medium/high).
SEVERITY_PRIORITY = {"critical": "high", "high": "high", "medium": "medium", "low": "low"}
# Default due date for a new card, in days from today; None = no due date.
SEVERITY_DUE_DAYS = {"critical": 3, "high": 14, "medium": 30, "low": None}

SOURCE_MAX_LENGTH = 100
FINGERPRINT_MAX_LENGTH = 200
FINDINGS_MAX = 200
REMIND_AFTER_DAYS_DEFAULT = 30
EXPECT_WITHIN_MAX = 60 * 24 * 366   # minutes
SYSTEM_MAX_LENGTH = 50
ADDRESS_MAX_LENGTH = 100
FACTS_MAX = 30
FACT_LABEL_MAX_LENGTH = 40
FACT_VALUE_MAX_LENGTH = 200
SILENT_FINGERPRINT = "homebase:stopped-reporting"
# Category for automation cards when a report doesn't name one. Created on
# first use (by the server, so the reporting AI needs no admin rights).
DEFAULT_CATEGORY = "Security"
DEFAULT_CATEGORY_COLOR = "red"


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _text(value: Any, field: str, max_length: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field} is required and must be a non-empty string.")
    value = value.strip()
    if len(value) > max_length:
        raise ValidationError(f"{field} must be at most {max_length} characters.")
    return value


def _severity(value: Any, where: str) -> str:
    if not isinstance(value, str) or value.strip().lower() not in SEVERITIES:
        raise ValidationError(f"{where}.severity must be one of: {', '.join(SEVERITIES)}.")
    return value.strip().lower()


def _facts(value: Any) -> list:
    if not isinstance(value, list) or len(value) > FACTS_MAX:
        raise ValidationError(f"facts must be a list of at most {FACTS_MAX} [label, value] pairs.")
    clean = []
    for index, fact in enumerate(value):
        if not isinstance(fact, list) or len(fact) != 2:
            raise ValidationError(f"facts[{index}] must be a [label, value] pair.")
        clean.append([_text(fact[0], f"facts[{index}] label", FACT_LABEL_MAX_LENGTH),
                      _text(fact[1], f"facts[{index}] value", FACT_VALUE_MAX_LENGTH)])
    return clean


def _owner_id(conn: sqlite3.Connection, owner: Any) -> Optional[int]:
    """Owner as a user id, or a username (scripts know names, not ids)."""
    if owner in (None, ""):
        return None
    if isinstance(owner, str) and not owner.strip().isdigit():
        row = conn.execute(
            "SELECT id FROM users WHERE username = ? AND active = 1 AND role != 'dashboard'", (owner.strip(),)
        ).fetchone()
        if row is None:
            raise ValidationError(f"owner {owner!r} is not an active user.")
        return row["id"]
    if isinstance(owner, str):
        owner = int(owner)
    return owner  # an id; cards.create_card validates it


def validate_report(conn: sqlite3.Connection, data: dict) -> dict:
    """Check the whole report before touching the board, so a bad finding
    halfway through can't leave a half-applied run."""
    source = _text(data.get("source"), "source", SOURCE_MAX_LENGTH)
    findings = data.get("findings")
    if not isinstance(findings, list):
        raise ValidationError("findings must be a list (it may be empty).")
    if len(findings) > FINDINGS_MAX:
        raise ValidationError(f"a report may hold at most {FINDINGS_MAX} findings.")
    complete = data.get("complete", True)
    if not isinstance(complete, bool):
        raise ValidationError("complete must be true or false.")
    close_fixed = data.get("close_fixed", False)
    if not isinstance(close_fixed, bool):
        raise ValidationError("close_fixed must be true or false.")
    expect = data.get("expect_within")
    if expect is not None and (isinstance(expect, bool) or not isinstance(expect, int)
                               or not 1 <= expect <= EXPECT_WITHIN_MAX):
        raise ValidationError(f"expect_within must be minutes, from 1 to {EXPECT_WITHIN_MAX}, or null.")
    system = data.get("system")
    if system is not None:
        system = _text(system, "system", SYSTEM_MAX_LENGTH)
    facts = _facts(data.get("facts", []))
    address = data.get("address") or ""
    if address:
        address = _text(address, "address", ADDRESS_MAX_LENGTH)
    if (facts or address) and system is None:
        raise ValidationError("facts and address need a system: the tool they are about.")
    remind = data.get("remind_after_days", REMIND_AFTER_DAYS_DEFAULT)
    if remind is not None and (isinstance(remind, bool) or not isinstance(remind, int) or remind < 1):
        raise ValidationError("remind_after_days must be a positive integer, or null for no reminders.")

    clean, seen = [], set()
    for index, finding in enumerate(findings):
        where = f"findings[{index}]"
        if not isinstance(finding, dict):
            raise ValidationError(f"{where} must be an object.")
        fingerprint = _text(finding.get("fingerprint"), f"{where}.fingerprint", FINGERPRINT_MAX_LENGTH)
        if fingerprint in seen:
            raise ValidationError(f"{where}.fingerprint {fingerprint!r} appears twice in this report.")
        seen.add(fingerprint)
        title = validate_title(finding.get("title"))
        description = validate_description(finding.get("description"))
        due_date = validate_date(finding.get("due_date"), "due_date")
        clean.append({
            "fingerprint": fingerprint,
            "title": title,
            "description": description,
            "severity": _severity(finding.get("severity"), where),
            "due_date": due_date,
        })

    owner = _owner_id(conn, data.get("owner"))
    validate_owner(conn, owner)
    category = card_repo._validate_category(conn, data.get("category"))
    return {"source": source, "findings": clean, "complete": complete,
            "close_fixed": close_fixed, "expect_within": expect,
            "system": system, "address": address, "facts": facts,
            "remind_after_days": remind, "owner": owner, "category": category}


# ---------------------------------------------------------------------------
# Applying a report
# ---------------------------------------------------------------------------

def _default_category(conn: sqlite3.Connection) -> str:
    """The stored name of the default category, creating it if missing."""
    existing = category_repo._find_by_name(conn, DEFAULT_CATEGORY)
    if existing is not None:
        return existing
    # Runs inside the report's transaction, so no other report can create it first.
    return category_repo.create_category(conn, DEFAULT_CATEGORY, DEFAULT_CATEGORY_COLOR)["name"]


def _finding_rows(conn: sqlite3.Connection, source: str) -> dict[str, dict]:
    rows = conn.execute(
        """
        SELECT af.*, c.status AS card_status, c.deleted_at AS card_deleted_at
        FROM automation_findings af JOIN cards c ON c.id = af.card_id
        WHERE af.source = ?
        """,
        (source,),
    ).fetchall()
    return {row["fingerprint"]: dict(row) for row in rows}


def _days_since(stamp: str, now: datetime) -> int:
    return (now - parse_iso(stamp)).days


def _comment(conn, card_id: int, actor_id: int, body: str) -> None:
    card = card_repo.get_card(conn, card_id)
    comment_repo.create_comment(conn, card, actor_id, body)


def _previous_state_comment(today: str, card: dict) -> str:
    """Keep a card's current title and description in a comment before a scan
    overwrites them, so the card holds a running history until it's closed.

    Comments are capped shorter than card descriptions, so a long old
    description is truncated to fit.
    """
    header = f"Previous state before the {today} scan (kept for history):"
    title_line = f"Title: {card['title']}"
    suffix = "… (truncated)"
    room = comment_repo.COMMENT_MAX_LENGTH - len(header) - len(title_line) - 2
    desc = card["description"] or ""
    if len(desc) > room:
        cut = max(room - len(suffix), 0)
        desc = desc[:cut] + (suffix if cut else "")
    return "\n".join([header, title_line, desc])


def _tell_recipient(conn, report: dict, card: dict, actor_id: int, detail: str) -> None:
    """Ring the report's owner about a card the reporting account still owns.

    Once someone has taken the card over, its comments already reach them,
    so this stays quiet."""
    if card["owner_id"] == actor_id:
        comment_repo.notify(conn, report["owner"], actor_id, "automation", card["id"],
                            detail=detail)


def apply_report(conn: sqlite3.Connection, report: dict, actor_id: int,
                 now: Optional[datetime] = None) -> dict:
    """Bring the board in line with one report. Returns what happened, by card id.

    The whole report is one transaction: it applies completely or not at all,
    and a second report sent at the same moment waits, then sees its cards.

    `now` is injectable so tests can fast-forward to reminder time.
    """
    now = now or datetime.now(timezone.utc)
    with database.transaction(conn):
        # Replaced on every report, so one without expect_within ends the promise.
        conn.execute("DELETE FROM automation_sources WHERE source = ?", (report["source"],))
        if report["expect_within"]:
            conn.execute(
                "INSERT INTO automation_sources (source, reported_at, expect_within, reporter_id, owner_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (report["source"], iso(now), report["expect_within"], actor_id, report["owner"]))
        conn.execute("DELETE FROM automation_systems WHERE source = ?", (report["source"],))
        if report["system"]:
            conn.execute("INSERT INTO automation_systems (source, system, address, facts, reported_at) "
                         "VALUES (?, ?, ?, ?, ?)",
                         (report["source"], report["system"], report["address"], json.dumps(report["facts"]), iso(now)))
        return _apply(conn, report, actor_id, now)


def log_report(conn: sqlite3.Connection, report: dict, result: dict, **who) -> None:
    """Add an applied report to the Activity log. `who` (user, via) when nobody is signed in."""
    for card_id in result["created"]:
        card = card_repo.get_card(conn, card_id)
        activity.record("card.create", card_id=card_id, title=card["title"],
                        changes=activity.card_changes({}, card), **who)
    changed = {key: ids for key, ids in result.items() if ids and key not in ("unchanged", "suppressed")}
    # A scanner that reports every few minutes would fill the log with "nothing new".
    if changed or not (report["expect_within"] or report["system"]):
        if result["suppressed"]:
            changed["suppressed"] = result["suppressed"]
        activity.record("automation.report", source=report["source"],
                        findings=len(report["findings"]), **changed, **who)


def list_systems(conn: sqlite3.Connection) -> list[dict]:
    """Every watched tool with its health, for the Systems page. `state` is the first that fits:

    - silent: a source stopped reporting, so nobody knows. Dismissing that card
      (a retired scanner) takes the system off the list.
    - critical: a critical finding is open, or dismissed but still there: a dead
      system never looks healthy.
    - warning: it works, but another finding is open.
    - ok
    """
    sources = conn.execute(
        "SELECT s.*, src.flagged_at FROM automation_systems s LEFT JOIN automation_sources src USING (source) "
        "ORDER BY s.system COLLATE NOCASE, s.address, s.source").fetchall()
    findings: dict[str, list] = {}
    for row in conn.execute(
            """
            SELECT af.*, c.title, c.status, c.deleted_at
            FROM automation_findings af JOIN cards c ON c.id = af.card_id
            WHERE af.source IN (SELECT source FROM automation_systems)
            ORDER BY af.first_seen, af.id
            """):
        findings.setdefault(row["source"], []).append(row)

    done = workflow.done_status()
    systems: dict[tuple, dict] = {}
    retired = set()
    for source in sources:
        key = (source["system"], source["address"])
        system = systems.setdefault(key, {
            "system": source["system"], "address": source["address"], "state": "ok", "reported_at": "", "checks": [], "findings": []})
        system["reported_at"] = max(system["reported_at"], source["reported_at"])
        system["checks"].append({"source": source["source"], "reported_at": source["reported_at"],
                                 "facts": json.loads(source["facts"])})
        if source["flagged_at"]:
            system["state"] = "silent"
        for row in findings.get(source["source"], []):
            ignored = bool(row["dismissed_at"] or row["deleted_at"])
            if row["fingerprint"] == SILENT_FINGERPRINT and source["flagged_at"] and ignored:
                retired.add(key)
            still_critical = row["severity"] == "critical" and row["last_seen"] == source["reported_at"]
            if still_critical if ignored else row["status"] != done:
                system["findings"].append({"card_id": row["card_id"], "title": row["title"],
                                           "severity": row["severity"], "first_seen": row["first_seen"]})
    for system in systems.values():
        system["findings"].sort(key=lambda found: SEVERITIES.index(found["severity"]))
        if system["state"] != "silent" and system["findings"]:
            system["state"] = "critical" if system["findings"][0]["severity"] == "critical" else "warning"
    return [system for key, system in systems.items() if key not in retired]


def forget_system(conn: sqlite3.Connection, system: str, address: str) -> bool:
    """Take a system off the Systems page, and stop expecting its reports. Its cards stay.

    Its next report, if its script still runs, brings it back."""
    with database.transaction(conn):
        sources = conn.execute("SELECT source FROM automation_systems WHERE system = ? AND address = ?",
                               (system, address)).fetchall()
        for table in ("automation_sources", "automation_systems"):
            conn.executemany(f"DELETE FROM {table} WHERE source = ?", [(row["source"],) for row in sources])
    return bool(sources)


def flag_silent(conn: sqlite3.Connection, since: datetime, now: Optional[datetime] = None) -> int:
    """Add a card for each source that is overdue with its report. Returns how many.

    `since` is when Homebase started: nothing could report while it was off, so every
    source gets its full time again from then, or a day if that's less: a weekly one would
    never be late if Homebase restarts every week.
    """
    now = now or datetime.now(timezone.utc)

    def overdue() -> list:
        return [row for row in conn.execute("SELECT * FROM automation_sources WHERE flagged_at IS NULL")
                if now - parse_iso(row["reported_at"]) > (within := timedelta(minutes=row["expect_within"]))
                and now - since > min(within, timedelta(days=1))]

    if not overdue():
        return 0   # the usual case: nothing to write, so don't wait for the write lock
    with database.transaction(conn):
        rows = overdue()   # again under the lock: a report may just have arrived
        for row in rows:
            conn.execute("UPDATE automation_sources SET flagged_at = ? WHERE source = ?",
                         (iso(now), row["source"]))
            _apply(conn, {
                "source": row["source"], "owner": row["owner_id"], "category": None,
                "complete": False, "close_fixed": False, "remind_after_days": None,
                "findings": [{
                    "fingerprint": SILENT_FINGERPRINT, "severity": "high", "due_date": None,
                    "title": f"[{row['source']}] has stopped reporting",
                    "description": f"Homebase expects a report from {row['source']} at least every "
                                   f"{row['expect_within']} minutes and the last one came at "
                                   f"{row['reported_at']}. Until it reports again, problems it watches "
                                   "for go unnoticed.\n\nCheck the machine and schedule it runs on. "
                                   "This task closes by itself on the next report; if you retired the "
                                   "scanner, dismiss it.",
                }],
            }, row["reporter_id"], now)
    return len(rows)


def _close(conn, report: dict, row: dict, actor_id: int, now_iso: str) -> None:
    """Move a fixed finding's card to Done and say so.

    The card goes back to the reporting account: nobody finished it by hand,
    and if the problem returns it rings as a new finding, not as a comment."""
    card = card_repo.get_card(conn, row["card_id"])
    recipient = report["owner"] if card["owner_id"] in (None, actor_id) else card["owner_id"]
    card_repo.update_card(conn, card["id"], {"status": workflow.done_status(), "owner": actor_id}, actor_id)
    conn.execute(
        "UPDATE automation_findings SET missing_since = NULL, reviewed_at = COALESCE(reviewed_at, ?) "
        "WHERE id = ?", (now_iso, row["id"]))
    _comment(conn, card["id"], actor_id, f"Fixed: no longer detected at {now_iso}, so this task is done.")
    comment_repo.notify(conn, recipient, actor_id, "automation", card["id"], detail="fixed")


def _apply(conn: sqlite3.Connection, report: dict, actor_id: int, now: datetime) -> dict:
    """The work of apply_report, inside its transaction: nothing here may commit."""
    now_iso = iso(now)
    today = now.date().isoformat()
    source = report["source"]
    existing = _finding_rows(conn, source)
    category = report["category"] or _default_category(conn)
    result = {key: [] for key in ("created", "updated", "reopened", "reminded",
                                  "unchanged", "missing", "closed", "suppressed")}
    first_column = workflow.ordered_statuses()[0]
    done_column = workflow.done_status()

    for finding in report["findings"]:
        row = existing.get(finding["fingerprint"])
        severity = finding["severity"]

        if row is None:
            due = finding["due_date"]
            if due is None and SEVERITY_DUE_DAYS[severity] is not None:
                due = (now.date() + timedelta(days=SEVERITY_DUE_DAYS[severity])).isoformat()
            card = card_repo.create_card(
                conn, title=finding["title"], description=finding["description"],
                status=first_column, priority=SEVERITY_PRIORITY[severity],
                category=category, due_date=due,
                created_by=actor_id, owner=actor_id,
            )
            conn.execute(
                """
                INSERT INTO automation_findings
                    (card_id, source, fingerprint, severity, first_seen, last_seen)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (card["id"], source, finding["fingerprint"], severity, now_iso, now_iso),
            )
            _tell_recipient(conn, report, card, actor_id, severity)
            result["created"].append(card["id"])
            continue

        card_id = row["card_id"]
        conn.execute("UPDATE automation_findings SET last_seen = ? WHERE id = ?", (now_iso, row["id"]))
        if row["dismissed_at"] or row["card_deleted_at"]:
            result["suppressed"].append(card_id)
            continue

        card = card_repo.get_card(conn, card_id)
        notes = []
        changes = {}
        if not card["category"]:
            # Cards from before the default category existed; a category
            # someone chose by hand is never overwritten.
            changes["category"] = category
        if finding["title"] != card["title"]:
            changes["title"] = finding["title"]
        if finding["description"] != card["description"]:
            changes["description"] = finding["description"]
        if severity != row["severity"]:
            changes["priority"] = SEVERITY_PRIORITY[severity]
            notes.append(f"severity {row['severity']} → {severity}")
            conn.execute("UPDATE automation_findings SET severity = ? WHERE id = ?", (severity, row["id"]))

        # Keep the card's current title/description before overwriting them,
        # so the card holds a running history until it's closed.
        history = None
        if "title" in changes or "description" in changes:
            history = _previous_state_comment(today, card)

        if row["card_status"] == done_column:
            changes["status"] = first_column
            card_repo.update_card(conn, card_id, changes)
            conn.execute(
                "UPDATE automation_findings SET reviewed_at = NULL, reviewed_by = NULL, "
                "missing_since = NULL, last_reminded_at = NULL, first_seen = ? WHERE id = ?",
                (now_iso, row["id"]),
            )
            if history:
                _comment(conn, card_id, actor_id, history)
            _comment(conn, card_id, actor_id,
                     f"Detected again on {today} after being marked done, so it's back in the "
                     "Automation tab for review.")
            _tell_recipient(conn, report, card, actor_id, "reopened")
            result["reopened"].append(card_id)
            continue

        if changes:
            card_repo.update_card(conn, card_id, changes)
        if row["missing_since"]:
            conn.execute("UPDATE automation_findings SET missing_since = NULL WHERE id = ?", (row["id"],))
            notes.insert(0, "detected again after it went missing")
        if history:
            _comment(conn, card_id, actor_id, history)
        if notes:
            _comment(conn, card_id, actor_id, f"Scan on {today}: " + "; ".join(notes) + ".")
        if notes or changes:
            result["updated"].append(card_id)

        remind = report["remind_after_days"]
        since = row["last_reminded_at"] or row["first_seen"]
        if remind and _days_since(since, now) >= remind:
            age = _days_since(row["first_seen"], now)
            _comment(conn, card_id, actor_id,
                     f"Reminder: this has been open for {age} days and the scan on {today} "
                     "still detects it.")
            _tell_recipient(conn, report, card, actor_id, "still-open")
            conn.execute("UPDATE automation_findings SET last_reminded_at = ? WHERE id = ?",
                         (now_iso, row["id"]))
            result["reminded"].append(card_id)
        elif not (notes or changes):
            result["unchanged"].append(card_id)

    reported = {f["fingerprint"] for f in report["findings"]}
    for fingerprint, row in existing.items():
        silent = fingerprint == SILENT_FINGERPRINT   # any report at all proves that one fixed
        if (fingerprint in reported or not (report["complete"] or silent) or row["dismissed_at"]
                or row["card_deleted_at"] or row["card_status"] == done_column):
            continue
        if report["close_fixed"] or silent:
            _close(conn, report, row, actor_id, now_iso)
            result["closed"].append(row["card_id"])
            continue
        if row["missing_since"]:
            continue
        conn.execute("UPDATE automation_findings SET missing_since = ? WHERE id = ?",
                     (now_iso, row["id"]))
        _comment(conn, row["card_id"], actor_id,
                 f"No longer reported by the scan on {today}. If it's fixed, mark this task Done.")
        result["missing"].append(row["card_id"])

    return result


# ---------------------------------------------------------------------------
# Review actions (from the Automation tab)
# ---------------------------------------------------------------------------

def get_finding(conn: sqlite3.Connection, card_id: int) -> Optional[dict]:
    row = conn.execute("SELECT * FROM automation_findings WHERE card_id = ?", (card_id,)).fetchone()
    return dict(row) if row else None


def mark_reviewed(conn: sqlite3.Connection, card_id: int, user_id: int) -> None:
    """Accept onto the board. A card still owned by the account that reported
    it becomes the accepting person's; one someone already reassigned keeps
    its owner."""
    now = utcnow_iso()
    with database.transaction(conn):
        conn.execute(
            "UPDATE automation_findings SET reviewed_at = ?, reviewed_by = ? WHERE card_id = ?",
            (now, user_id, card_id),
        )
        conn.execute(
            "UPDATE cards SET owner_id = ?, updated_at = ? WHERE id = ? AND owner_id = created_by",
            (user_id, now, card_id),
        )


def set_dismissed(conn: sqlite3.Connection, card_id: int, user_id: int, dismissed: bool) -> None:
    """Dismiss (won't fix / false positive): later scans leave the card alone.
    The card itself goes to Done. Un-dismissing only lifts the suppression."""
    if dismissed:
        conn.execute(
            "UPDATE automation_findings SET dismissed_at = ?, reviewed_at = COALESCE(reviewed_at, ?), "
            "reviewed_by = COALESCE(reviewed_by, ?) WHERE card_id = ?",
            (utcnow_iso(), utcnow_iso(), user_id, card_id),
        )
    else:
        conn.execute("UPDATE automation_findings SET dismissed_at = NULL WHERE card_id = ?", (card_id,))
    conn.commit()
