"""The background worker: due reminders on time, and phone notifications.

Before this, reminders and due cards only reached the bell when someone's bell
asked for news. Now one thread does it every TICK_SECONDS, then hands new
notifications to push.py.

Each gunicorn worker starts a thread once it is running (create_app with
scheduler=True, called inside the worker after the fork; serve.py never uses
--preload). Only one does the work: each tries a non-blocking flock on
data/push/scheduler.lock every tick and the holder keeps the file open. If that
process exits or is killed, the operating system releases the lock and another
worker's thread takes over on its next tick. The thread has its own SQLite
connection.

Not started by create_app() on its own, so tests and the Flask CLI never run
it; HOMEBASE_SCHEDULER=0 turns it off.
"""

import fcntl
import logging
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from homebase import config, database
from homebase.common.errors import ValidationError
from homebase.features import ai_servers, automation, ideas, integrations, outdoor, push, push_keys
from homebase.features import reminders as reminder_repo

TICK_SECONDS = 10
AI_RETRY_SECONDS = 15 * 60   # after the AI didn't answer
LOCK_NAME = "scheduler.lock"
logger = logging.getLogger("homebase")

_started = None   # the running Scheduler in this process, if any
_start_lock = threading.Lock()


class Scheduler:
    def __init__(self, database_path: Path, push_dir: Path | None = None, interval: float = TICK_SECONDS,
                 app=None):
        self.app = app   # for the Activity log's location; None in some tests
        self.database_path = Path(database_path)
        self.push_dir = Path(push_dir or self.database_path.parent / "push")
        self.interval = interval
        self.started_at = datetime.now(timezone.utc)
        self.stop_event = threading.Event()
        self.thread = None
        self._lock_file = None
        self._conn = None
        self.sorting = None      # the thread asking the AI which tasks are outdoors
        self._ask_after = 0.0

    # The lock -------------------------------------------------------------

    def try_lock(self) -> bool:
        """True if this process is (now) the one that does the work."""
        if self._lock_file is not None:
            return True
        self.push_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        handle = open(self.push_dir / LOCK_NAME, "a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()))
        handle.flush()
        self._lock_file = handle
        logger.info("Background worker active in process %s", os.getpid())
        return True

    def release(self) -> None:
        if self._lock_file is not None:
            try:
                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_UN)
            finally:
                self._lock_file.close()
                self._lock_file = None
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # The work -------------------------------------------------------------

    def connection(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = database.connect(self.database_path)
        return self._conn

    def tick(self) -> dict:
        """One round of work, inside the app so device removals reach the Activity log."""
        if self.app is None:
            return self._tick()
        with self.app.app_context():
            return self._tick()

    def _tick(self) -> dict:
        """Each step is separate so one failing doesn't stop the rest."""
        conn = self.connection()
        result = {}
        try:
            users = [row["id"] for row in conn.execute("SELECT id FROM users WHERE active = 1 AND role != 'dashboard'")]
            result["due"] = sum(reminder_repo.due_notices(conn, uid) for uid in users)
        except sqlite3.Error:
            logger.exception("Background worker: could not add due reminders")
        try:
            result["ideas"] = ideas.monthly_nudges(conn)
        except sqlite3.Error:
            logger.exception("Background worker: could not add the ideas nudge")
        try:
            integrations.hand_out(conn)
            result["checks"] = integrations.take_in(conn)   # before looking for silence
        except (OSError, sqlite3.Error):
            logger.exception("Background worker: could not exchange work with the checks container")
        try:
            result["silent"] = automation.flag_silent(conn, self.started_at)
        except (sqlite3.Error, ValidationError):
            logger.exception("Background worker: could not check for scanners that stopped reporting")
        try:
            result["late"] = integrations.flag_late(conn)
        except (sqlite3.Error, ValidationError):
            logger.exception("Background worker: could not check for playbooks that didn't run")
        try:
            self._sort_outdoor(conn)
        except (OSError, sqlite3.Error):
            logger.exception("Background worker: could not look for outdoor tasks")
        try:
            result["queued"] = push.queue(conn)
            push.housekeeping(conn)
        except sqlite3.Error:
            logger.exception("Background worker: could not queue notifications")
        try:
            result.update(push.send_pending(conn, push_dir=self.push_dir))
        except Exception:
            logger.exception("Background worker: could not send notifications")
        return result

    def _sort_outdoor(self, conn: sqlite3.Connection) -> None:
        """In a thread of its own: an AI can take a minute, and reminders shouldn't wait for it."""
        if (self.sorting and self.sorting.is_alive()) or time.monotonic() < self._ask_after:
            return
        cards = outdoor.unsorted(conn, config.CHECKS_DIR)
        if cards:
            self.sorting = threading.Thread(target=self._ask_outdoor, args=(cards,), name="homebase-outdoor", daemon=True)
            self.sorting.start()

    def _ask_outdoor(self, cards: list[dict]) -> None:
        conn = database.connect(self.database_path)
        try:
            outdoor.sort(conn, cards)
        except Exception as error:
            self._ask_after = time.monotonic() + AI_RETRY_SECONDS
            logger.warning("Could not ask the AI about outdoor tasks: %s", error if isinstance(error, ai_servers.AiError) else type(error).__name__)
        finally:
            conn.close()

    def run(self) -> None:
        if push_keys.disabled_reason() is None:
            try:
                push_keys.ensure_key(self.push_dir)
            except OSError:
                logger.exception("Could not make the push notification key")
        while not self.stop_event.is_set():
            try:
                if self.try_lock():
                    self.tick()
            except Exception:
                logger.exception("Background worker tick failed")
            self.stop_event.wait(self.interval)
        self.release()

    def start(self) -> "Scheduler":
        self.thread = threading.Thread(target=self.run, name="homebase-scheduler", daemon=True)
        self.thread.start()
        return self

    def stop(self, timeout: float = 5) -> None:
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout)


def start(database_path: Path, app=None) -> Scheduler | None:
    """Start this process's worker thread once (no-op when turned off or already running)."""
    global _started
    if not config.SCHEDULER:
        logger.info("Background worker turned off (HOMEBASE_SCHEDULER=0)")
        return None
    with _start_lock:
        if _started is not None and _started.thread is not None and _started.thread.is_alive():
            return _started
        _started = Scheduler(database_path, app=app).start()
        return _started
