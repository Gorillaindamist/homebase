"""Archive: finished cards leave the board but are kept, and can be purged by hand.

- Archiving hides a Done card from the board, table, calendar and
  GET /api/cards. Its comments, epic link and finding history stay, and it
  can be restored at any time. Moving an archived card to another column
  restores it too, which is how a recurring automated finding comes back.
- Archiving an epic archives its cards too, and needs all of them in Done.
  Restoring it brings back the cards that were archived with it. If one of its
  cards returns to the board some other way, the epic comes back as well.
- Auto-archive: Done cards not updated for config.ARCHIVE_AFTER_DAYS (30 by
  default; 0 turns it off) are archived. It runs at most every few minutes per
  worker, when someone loads the board or the archive.
- Purge (admins, manual only): archived cards from before a date are first
  written to a JSON export (cards, comments, finding history) and a CSV, kept
  under data/archive-exports/, and only then deleted for good.

All SQL for the archive lives here, like cards.py.
"""

import csv
import io
import json
import os
import re
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from homebase import config, database
from homebase.common.clock import utcnow_iso
from homebase.common.errors import ValidationError
from homebase.features import cards as card_repo
from homebase.features import comments as comment_repo
from homebase.features import epics as epic_repo
from homebase.features import workflow

AUTO_ARCHIVE_EVERY_SECONDS = 300
LIST_MAX = 200
EXPORT_NAME_RE = re.compile(r"^purge-\d{8}-\d{6}\.(json|csv)$")

# time.monotonic() of the last run; None until the first one. (Not 0.0: the
# monotonic clock starts near zero at boot, so 0.0 would skip the first runs
# on a machine that has been up for less than AUTO_ARCHIVE_EVERY_SECONDS.)
_last_auto_run: Optional[float] = None


def _renumber(conn: sqlite3.Connection, status: str) -> None:
    for index, cid in enumerate(card_repo._column_ids(conn, status)):
        conn.execute("UPDATE cards SET position = ? WHERE id = ?", (index, cid))


# ---------------------------------------------------------------------------
# Archive and restore
# ---------------------------------------------------------------------------

def archive_card(conn: sqlite3.Connection, card_id: int, user_id: Optional[int]) -> Optional[dict]:
    """Archive one Done card. None if the card doesn't exist."""
    card = card_repo.get_card(conn, card_id)
    if card is None:
        return None
    if card["archived_at"]:
        raise ValidationError("That card is already archived.")
    if card["status"] != workflow.done_status():
        raise ValidationError(f"Only cards in {workflow.label_for(workflow.done_status())} can be archived.")
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "UPDATE cards SET archived_at = ?, archived_by = ? WHERE id = ? AND archived_at IS NULL",
            (utcnow_iso(), user_id, card_id),
        )
        _renumber(conn, card["status"])
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return card_repo.get_card(conn, card_id)


def restore_card(conn: sqlite3.Connection, card_id: int) -> Optional[dict]:
    """Put an archived card back at the end of its column. None if it isn't archived."""
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status FROM cards WHERE id = ? AND archived_at IS NOT NULL AND deleted_at IS NULL",
            (card_id,),
        ).fetchone()
        if row is None:
            conn.rollback()
            return None
        conn.execute(
            "UPDATE cards SET archived_at = NULL, archived_by = NULL, position = ?, updated_at = ? WHERE id = ?",
            (card_repo._next_position(conn, row["status"]), utcnow_iso(), card_id),
        )
        card_repo._unarchive_epic_of(conn, card_id)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return card_repo.get_card(conn, card_id)


def archive_epic(conn: sqlite3.Connection, epic_id: int, user_id: Optional[int]) -> Optional[tuple[dict, list[int]]]:
    """Archive an epic and its cards, if they are all in Done (cards in the trash don't count).

    Returns the epic and the ids of the cards archived with it, or None if the
    epic doesn't exist.
    """
    with database.transaction(conn):
        epic = epic_repo.get_epic(conn, epic_id)
        if epic is None:
            return None
        if epic["archived_at"]:
            raise ValidationError("That epic is already archived.")
        left = epic["card_count"] - epic["done_count"]
        if left:
            done = workflow.label_for(workflow.done_status())
            raise ValidationError(f"Not archived: {left} of this epic's cards {'is' if left == 1 else 'are'} "
                                  f"not in {done} yet.")
        ids = [row["id"] for row in conn.execute(
            "SELECT id FROM cards WHERE epic_id = ? AND archived_at IS NULL AND deleted_at IS NULL ORDER BY id",
            (epic_id,))]
        # The shared timestamp is how restore_epic finds these cards again.
        stamp = utcnow_iso()
        conn.execute("UPDATE epics SET archived_at = ?, archived_by = ? WHERE id = ?", (stamp, user_id, epic_id))
        conn.execute(
            "UPDATE cards SET archived_at = ?, archived_by = ? "
            "WHERE epic_id = ? AND archived_at IS NULL AND deleted_at IS NULL",
            (stamp, user_id, epic_id),
        )
        _renumber(conn, workflow.done_status())
    return epic_repo.get_epic(conn, epic_id), ids


def restore_epic(conn: sqlite3.Connection, epic_id: int) -> Optional[tuple[dict, list[int]]]:
    """Bring back an archived epic and the cards archived with it, at the end of
    their column. Returns both like archive_epic, or None if it isn't archived."""
    with database.transaction(conn):
        epic = epic_repo.get_epic(conn, epic_id)
        if epic is None or not epic["archived_at"]:
            return None
        cards = conn.execute(
            "SELECT id, status FROM cards WHERE epic_id = ? AND archived_at = ? AND deleted_at IS NULL "
            "ORDER BY position, id",
            (epic_id, epic["archived_at"]),
        ).fetchall()
        conn.execute("UPDATE epics SET archived_at = NULL, archived_by = NULL WHERE id = ?", (epic_id,))
        for card in cards:
            # updated_at too, so auto-archive doesn't take them straight back.
            conn.execute(
                "UPDATE cards SET archived_at = NULL, archived_by = NULL, position = ?, updated_at = ? WHERE id = ?",
                (card_repo._next_position(conn, card["status"]), utcnow_iso(), card["id"]),
            )
    return epic_repo.get_epic(conn, epic_id), [card["id"] for card in cards]


def auto_archive(conn: sqlite3.Connection, days: int, now: Optional[datetime] = None) -> list[int]:
    """Archive Done cards not updated for `days` days. Returns their ids."""
    if days <= 0:
        return []
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        conn.execute("BEGIN IMMEDIATE")
        ids = [row["id"] for row in conn.execute(
            """
            SELECT id FROM cards
            WHERE status = ? AND archived_at IS NULL AND deleted_at IS NULL AND updated_at < ?
            ORDER BY id
            """,
            (workflow.done_status(), cutoff),
        )]
        if ids:
            marks = ",".join("?" * len(ids))
            conn.execute(f"UPDATE cards SET archived_at = ?, archived_by = NULL WHERE id IN ({marks})",
                         (stamp, *ids))
            _renumber(conn, workflow.done_status())
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return ids


def maybe_auto_archive(conn: sqlite3.Connection) -> list[int]:
    """auto_archive, at most once per AUTO_ARCHIVE_EVERY_SECONDS in this process."""
    global _last_auto_run
    now = time.monotonic()
    if _last_auto_run is not None and now - _last_auto_run < AUTO_ARCHIVE_EVERY_SECONDS:
        return []
    _last_auto_run = now
    return auto_archive(conn, config.ARCHIVE_AFTER_DAYS)


# ---------------------------------------------------------------------------
# Browsing
# ---------------------------------------------------------------------------

def list_archive(conn: sqlite3.Connection, query: str = "", limit: int = 50, offset: int = 0) -> dict:
    """Archived cards, most recently archived first, optionally searched."""
    where = "cards.archived_at IS NOT NULL AND cards.deleted_at IS NULL"
    params: list[Any] = []
    query = (query or "").strip()
    if query:
        like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where += (" AND (cards.title LIKE ? ESCAPE '\\' OR cards.description LIKE ? ESCAPE '\\'"
                  " OR cards.category LIKE ? ESCAPE '\\'"
                  " OR cards.epic_id IN (SELECT id FROM epics WHERE title LIKE ? ESCAPE '\\'))")
        params += [like, like, like, like]
    total = conn.execute(f"SELECT COUNT(*) FROM cards WHERE {where}", params).fetchone()[0]
    rows = conn.execute(
        f"""
        SELECT cards.*, creator.username AS creator_name, owner.username AS owner_name,
               epic.title AS epic_title,
               (SELECT COUNT(*) FROM card_comments cc WHERE cc.card_id = cards.id) AS comment_count,
               {card_repo._AUTOMATION_COLUMNS}
        FROM cards
        LEFT JOIN users AS creator ON creator.id = cards.created_by
        LEFT JOIN users AS owner ON owner.id = cards.owner_id
        LEFT JOIN epics AS epic ON epic.id = cards.epic_id
        LEFT JOIN automation_findings AS af ON af.card_id = cards.id
        WHERE {where}
        ORDER BY cards.archived_at DESC, cards.id DESC
        LIMIT ? OFFSET ?
        """,
        (*params, limit, offset),
    ).fetchall()
    return {"total": total, "items": [dict(row) for row in rows]}


# ---------------------------------------------------------------------------
# Purge (export first, then delete)
# ---------------------------------------------------------------------------

def _validate_before(before: Any) -> str:
    if not isinstance(before, str):
        raise ValidationError("before must be a YYYY-MM-DD date.")
    try:
        return date.fromisoformat(before.strip()).isoformat()
    except ValueError as exc:
        raise ValidationError("before must be a valid YYYY-MM-DD date.") from exc


def _purge_ids(conn: sqlite3.Connection, before: str) -> list[int]:
    """Archived cards archived before the start of `before` (UTC)."""
    return [row["id"] for row in conn.execute(
        """
        SELECT id FROM cards
        WHERE archived_at IS NOT NULL AND deleted_at IS NULL AND archived_at < ?
        ORDER BY archived_at, id
        """,
        (before + "T00:00:00Z",),
    )]


def purge_preview(conn: sqlite3.Connection, before: Any) -> dict:
    clean = _validate_before(before)
    return {"before": clean, "count": len(_purge_ids(conn, clean))}


def _records(conn: sqlite3.Connection, ids: list[int]) -> list[dict]:
    out = []
    for card_id in ids:
        card = card_repo.get_card(conn, card_id)
        finding = conn.execute(
            "SELECT * FROM automation_findings WHERE card_id = ?", (card_id,)
        ).fetchone()
        out.append({"card": card, "comments": comment_repo.list_comments(conn, card_id),
                    "automation_finding": dict(finding) if finding else None})
    return out


CSV_COLUMNS = ["id", "title", "description", "status", "priority", "category", "epic_title",
               "owner_name", "creator_name", "start_date", "due_date", "created_at",
               "updated_at", "archived_at", "automation_source", "automation_fingerprint",
               "automation_severity", "comments"]


def _csv(records: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for record in records:
        row = dict(record["card"])
        row["comments"] = "\n".join(
            f"{c['created_at']} {c['username']}: {c['body']}" for c in record["comments"])
        writer.writerow(row)
    return buffer.getvalue()


def _write(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())


def export_and_purge(conn: sqlite3.Connection, before: Any, export_dir: Path,
                     user: str) -> dict:
    """Write the export files, then delete the cards. Nothing is deleted if
    there's nothing to purge or the export can't be written."""
    clean = _validate_before(before)
    ids = _purge_ids(conn, clean)
    if not ids:
        return {"before": clean, "purged": 0, "files": []}
    records = _records(conn, ids)
    now = datetime.now(timezone.utc)
    stem = "purge-" + now.strftime("%Y%m%d-%H%M%S")
    export_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(export_dir, 0o700)
    payload = {"exported_at": utcnow_iso(), "exported_by": user, "archived_before": clean,
               "count": len(records), "cards": records}
    json_path, csv_path = export_dir / f"{stem}.json", export_dir / f"{stem}.csv"
    _write(json_path, json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    _write(csv_path, _csv(records))

    marks = ",".join("?" * len(ids))
    try:
        conn.execute("BEGIN IMMEDIATE")
        # Comments, notifications and finding rows go with the cards (ON DELETE CASCADE).
        conn.execute(f"DELETE FROM cards WHERE id IN ({marks}) AND archived_at IS NOT NULL", ids)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"before": clean, "purged": len(ids), "card_ids": ids,
            "files": [json_path.name, csv_path.name]}


def list_exports(export_dir: Path) -> list[dict]:
    if not export_dir.is_dir():
        return []
    out = []
    for path in sorted(export_dir.iterdir(), reverse=True):
        if EXPORT_NAME_RE.match(path.name):
            stat = path.stat()
            out.append({"name": path.name, "bytes": stat.st_size,
                        "created_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc)
                        .strftime("%Y-%m-%dT%H:%M:%SZ")})
    return out
