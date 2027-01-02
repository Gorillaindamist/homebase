"""SQLite connection handling and schema initialization.

All card queries live in cards.py and all category queries in categories.py;
this module only manages connections and the schema. Timestamps are
ISO-8601 UTC strings so the schema carries over to PostgreSQL later without
data conversion.
"""

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'user', 'dashboard')),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    session_version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cards (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    status      TEXT    NOT NULL,
    position    INTEGER NOT NULL DEFAULT 0,
    priority    TEXT,
    category    TEXT,
    start_date  TEXT,
    due_date    TEXT,
    owner_id    INTEGER REFERENCES users(id),
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS categories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    created_at  TEXT    NOT NULL,
    color       TEXT    NOT NULL DEFAULT 'indigo'
);

CREATE TABLE IF NOT EXISTS api_keys (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id),
    name         TEXT    NOT NULL,
    prefix       TEXT    NOT NULL,
    token_hash   TEXT    NOT NULL UNIQUE,
    created_at   TEXT    NOT NULL,
    last_used_at TEXT,
    permissions  TEXT
);

CREATE INDEX IF NOT EXISTS idx_cards_status_position
    ON cards (status, position);

-- Failed sign-ins, used for login throttling (see auth.py). Kept in the
-- database rather than in memory so every gunicorn worker sees the same
-- counts; rows older than the throttling window are pruned on each failure.
CREATE TABLE IF NOT EXISTS login_failures (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ip        TEXT    NOT NULL,
    username  TEXT    NOT NULL COLLATE NOCASE,
    failed_at TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_login_failures_ip
    ON login_failures (ip, failed_at);

-- Epics: larger pieces of work that cards belong to (see epics.py).
-- Cards link to one through cards.epic_id (added in _migrate).
CREATE TABLE IF NOT EXISTS epics (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT    NOT NULL,
    description  TEXT    NOT NULL DEFAULT '',
    color        TEXT    NOT NULL DEFAULT 'blue',
    status       TEXT    NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done')),
    owner_id     INTEGER REFERENCES users(id),
    start_date   TEXT,
    due_date     TEXT,
    created_by   INTEGER REFERENCES users(id),
    created_at   TEXT    NOT NULL,
    updated_at   TEXT    NOT NULL
);

-- Comments on cards (see comments.py). Deleting a card deletes its comments.
CREATE TABLE IF NOT EXISTS card_comments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id     INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    body        TEXT    NOT NULL,
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_card_comments_card
    ON card_comments (card_id, id);

-- Per-user notifications behind the bell: mentions, comments on your cards,
-- cards assigned to you, your cards moved by someone else.
CREATE TABLE IF NOT EXISTS notifications (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    actor_id    INTEGER REFERENCES users(id),
    kind        TEXT    NOT NULL,
    card_id     INTEGER REFERENCES cards(id) ON DELETE CASCADE,
    comment_id  INTEGER REFERENCES card_comments(id) ON DELETE CASCADE,
    epic_id     INTEGER REFERENCES epics(id) ON DELETE CASCADE,
    detail      TEXT,
    created_at  TEXT    NOT NULL,
    read_at     TEXT,
    reminder_id INTEGER REFERENCES reminders(id) ON DELETE CASCADE,
    push_queued_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_notifications_user
    ON notifications (user_id, id);

-- Automated findings (see automation.py): one row per (source, fingerprint),
-- linked to the card that tracks it. Lets repeated scans update the same card
-- instead of creating duplicates.
CREATE TABLE IF NOT EXISTS automation_findings (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id          INTEGER NOT NULL UNIQUE REFERENCES cards(id) ON DELETE CASCADE,
    source           TEXT    NOT NULL,
    fingerprint      TEXT    NOT NULL,
    severity         TEXT    NOT NULL,
    first_seen       TEXT    NOT NULL,
    last_seen        TEXT    NOT NULL,
    missing_since    TEXT,
    last_reminded_at TEXT,
    reviewed_at      TEXT,
    reviewed_by      INTEGER REFERENCES users(id),
    dismissed_at     TEXT,
    UNIQUE (source, fingerprint)
);

-- Scanners that promised to report every `expect_within` minutes, so one that
-- stops gets a card instead of looking healthy (see automation.flag_silent).
CREATE TABLE IF NOT EXISTS automation_sources (
    source         TEXT    PRIMARY KEY,
    reported_at    TEXT    NOT NULL,
    expect_within  INTEGER NOT NULL,
    reporter_id    INTEGER NOT NULL REFERENCES users(id),
    owner_id       INTEGER REFERENCES users(id),
    flagged_at     TEXT
);

-- The tool each source watches, with what its latest report said about it: the
-- Systems page and Home's Systems widget (see automation.list_systems).
CREATE TABLE IF NOT EXISTS automation_systems (
    source       TEXT PRIMARY KEY,
    system       TEXT NOT NULL,
    facts        TEXT NOT NULL,
    reported_at  TEXT NOT NULL,
    address      TEXT NOT NULL DEFAULT ''
);

-- Tools connected on the Systems page (see integrations.py). `sealed` holds the
-- tool's key, which only the checks container can open. every: minutes.
CREATE TABLE IF NOT EXISTS integrations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tool        TEXT    NOT NULL,
    address     TEXT    NOT NULL,
    name        TEXT    NOT NULL DEFAULT '',   -- '': the tool's
    sealed      TEXT    NOT NULL,
    devices     TEXT    NOT NULL DEFAULT '[]',  -- JSON: the network's devices, as last reported
    every       INTEGER NOT NULL,
    owner_id    INTEGER NOT NULL REFERENCES users(id),
    paused      INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
    error       TEXT    NOT NULL DEFAULT '',
    created_at  TEXT    NOT NULL,
    api_key_id  INTEGER REFERENCES api_keys(id) ON DELETE SET NULL,   -- it sends playbook results with this
    jobs        TEXT    NOT NULL DEFAULT '[]',  -- JSON: the jobs its checker offers (jobs.validate_catalog)
    asked_at    TEXT    NOT NULL DEFAULT '',    -- when its checker last asked for a job
    UNIQUE (tool, address)
);

-- Jobs an admin asked a connected Ansible server to run (see jobs.py).
CREATE TABLE IF NOT EXISTS integration_requests (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    integration_id INTEGER NOT NULL REFERENCES integrations(id) ON DELETE CASCADE,
    job            TEXT    NOT NULL,
    label          TEXT    NOT NULL,
    inputs         TEXT    NOT NULL,                  -- JSON: {input: value}
    status         TEXT    NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'running', 'done', 'failed', 'cancelled')),
    asked_by       INTEGER NOT NULL REFERENCES users(id),
    asked_at       TEXT    NOT NULL,
    taken_at       TEXT,
    finished_at    TEXT,
    exit_code      INTEGER,
    hosts          TEXT    NOT NULL DEFAULT '{}',     -- JSON: the run's hosts, as in integration_runs
    messages       TEXT    NOT NULL DEFAULT '[]'      -- JSON: its debug messages, [{"task", "message"}]
);

-- The latest result of each playbook a connected Ansible server ran (see playbooks.py).
CREATE TABLE IF NOT EXISTS integration_runs (
    integration_id INTEGER NOT NULL REFERENCES integrations(id) ON DELETE CASCADE,
    playbook       TEXT    NOT NULL,
    is_check       INTEGER NOT NULL CHECK (is_check IN (0, 1)),
    hosts          TEXT    NOT NULL,
    seconds        INTEGER NOT NULL,
    ran_at         TEXT    NOT NULL,
    expected       TEXT    NOT NULL DEFAULT '',   -- how often it should run: a key of playbooks.EXPECTED, or ''
    late           INTEGER NOT NULL DEFAULT 0,    -- it didn't, and that was reported
    report         TEXT    NOT NULL DEFAULT '',   -- JSON: the Proxmox report it sent (playbooks._proxmox), or ''
    PRIMARY KEY (integration_id, playbook, is_check)
);

-- Private reminders (see reminders.py): each user sees only their own. The bell
-- gets one notification when remind_on arrives; notified_at records that.
-- A repeating one (repeat set) moves to its next date instead of finishing;
-- repeat_from is the date its schedule counts from. card_id links it to a card.
-- last_done_at / last_done_on: when a repeating one was last ticked, and the
-- date it was ticked for (Undo puts it back there).
CREATE TABLE IF NOT EXISTS reminders (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id),
    title        TEXT    NOT NULL,
    note         TEXT    NOT NULL DEFAULT '',
    remind_on    TEXT    NOT NULL,
    done_at      TEXT,
    notified_at  TEXT,
    created_at   TEXT    NOT NULL,
    repeat       TEXT    CHECK (repeat IN ('daily', 'weekly', 'monthly', 'yearly')),
    repeat_from  TEXT,
    card_id      INTEGER REFERENCES cards(id) ON DELETE SET NULL,
    last_done_at TEXT,
    last_done_on TEXT
);

CREATE INDEX IF NOT EXISTS idx_reminders_user
    ON reminders (user_id, done_at, remind_on);

-- Phones and browsers that get push notifications (see push.py). One row per
-- browser install; endpoint is the push service URL the browser gave us.
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id),
    endpoint        TEXT    NOT NULL UNIQUE,
    p256dh          TEXT    NOT NULL,
    auth            TEXT    NOT NULL,
    label           TEXT    NOT NULL DEFAULT '',
    hide_content    INTEGER NOT NULL DEFAULT 0 CHECK (hide_content IN (0, 1)),
    created_at      TEXT    NOT NULL,
    last_success_at TEXT,
    last_failure_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_push_subscriptions_user
    ON push_subscriptions (user_id);

-- One row per (notification, device): what was sent, and the retries left.
CREATE TABLE IF NOT EXISTS push_deliveries (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    notification_id  INTEGER NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    subscription_id  INTEGER NOT NULL REFERENCES push_subscriptions(id) ON DELETE CASCADE,
    status           TEXT    NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'sending', 'sent', 'failed', 'expired')),
    attempts         INTEGER NOT NULL DEFAULT 0,
    next_attempt_at  TEXT    NOT NULL,
    last_http_status INTEGER,
    last_error       TEXT,
    created_at       TEXT    NOT NULL,
    updated_at       TEXT    NOT NULL,
    UNIQUE (notification_id, subscription_id)
);

CREATE INDEX IF NOT EXISTS idx_push_deliveries_due
    ON push_deliveries (status, next_attempt_at);
CREATE INDEX IF NOT EXISTS idx_push_deliveries_subscription
    ON push_deliveries (subscription_id);

-- Which kinds of notification each person wants on their phones (see push.py
-- PUSH_TYPES). Only choices that were made are stored; the rest use the default.
CREATE TABLE IF NOT EXISTS push_preferences (
    user_id  INTEGER NOT NULL REFERENCES users(id),
    type     TEXT    NOT NULL,
    enabled  INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    PRIMARY KEY (user_id, type)
);

-- Ideas (see ideas.py): things someone might do, not yet on the board. A
-- private idea is seen only by the person who wrote it; a public one by
-- everyone, AI accounts included. Starting one makes a card (card_id) or,
-- for a bigger one, an epic (epic_id).
-- created_by is whose idea it is; added_by who wrote it down (an AI may add
-- one for someone).
CREATE TABLE IF NOT EXISTS ideas (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    notes       TEXT    NOT NULL DEFAULT '',
    category    TEXT,
    size        TEXT    CHECK (size IN ('afternoon', 'weekend', 'project')),
    visibility  TEXT    NOT NULL DEFAULT 'private' CHECK (visibility IN ('private', 'public')),
    status      TEXT    NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'parked', 'started')),
    card_id     INTEGER REFERENCES cards(id) ON DELETE SET NULL,
    epic_id     INTEGER REFERENCES epics(id) ON DELETE SET NULL,
    created_by  INTEGER NOT NULL REFERENCES users(id),
    added_by    INTEGER REFERENCES users(id),
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ideas_creator
    ON ideas (created_by, status);

-- Where each person put each idea on their Ideas canvas (see ideas.py).
-- Per person, so arranging a public idea doesn't move it for anyone else.
-- x is a fraction (0-1) of the canvas width the tile can move in, so the
-- layout keeps its shape on any screen; y is in pixels from the top; z is the
-- stacking order (the last one moved is on top).
CREATE TABLE IF NOT EXISTS idea_positions (
    user_id  INTEGER NOT NULL REFERENCES users(id),
    idea_id  INTEGER NOT NULL REFERENCES ideas(id) ON DELETE CASCADE,
    x        REAL    NOT NULL,
    y        INTEGER NOT NULL,
    z        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, idea_id)
);

-- Hidden achievements each person has found (see achievements.py). Kept once
-- found, even if the cards that earned one change later.
CREATE TABLE IF NOT EXISTS user_achievements (
    user_id      INTEGER NOT NULL REFERENCES users(id),
    key          TEXT    NOT NULL,
    unlocked_at  TEXT    NOT NULL,
    PRIMARY KEY (user_id, key)
);

-- What each person got done, kept after the card, epic or idea is deleted, so
-- the Hall, Momentum and achievements never go down (see achievements.log_completions).
-- kind: card, epic or idea; ref_id: its id, not a foreign key, so the row outlives it.
CREATE TABLE IF NOT EXISTS accomplishments (
    kind       TEXT    NOT NULL,
    ref_id     INTEGER NOT NULL,
    user_id    INTEGER,
    at         TEXT    NOT NULL,
    made_at    TEXT,
    due_date   TEXT,
    from_idea  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (kind, ref_id)
);
CREATE INDEX IF NOT EXISTS idx_accomplishments_user ON accomplishments (user_id, kind, at);

-- Each person's own settings (see preferences.py), one JSON value per key.
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id  INTEGER NOT NULL REFERENCES users(id),
    key      TEXT    NOT NULL,
    value    TEXT    NOT NULL,
    PRIMARY KEY (user_id, key)
);

-- The month each person last got the ideas nudge (see ideas.py), so it comes
-- at most once a month even after old notifications are pruned.
CREATE TABLE IF NOT EXISTS idea_nudges (
    user_id  INTEGER PRIMARY KEY REFERENCES users(id),
    month    TEXT    NOT NULL
);

-- The AIs the assistant can use (see ai_servers.py). api_key is readable, unlike integrations.sealed.
CREATE TABLE IF NOT EXISTS ai_servers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL COLLATE NOCASE UNIQUE,
    address     TEXT    NOT NULL,
    model       TEXT    NOT NULL,
    api_key     TEXT    NOT NULL DEFAULT '',
    is_default  INTEGER NOT NULL DEFAULT 0
);

-- What the AI added to each person's briefing on Home, the last one only (see briefing.py).
-- day: with a checksum of the prompt. role: what they were allowed to see when it was written.
CREATE TABLE IF NOT EXISTS briefing_notes (
    user_id  INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    day      TEXT    NOT NULL,
    made_at  TEXT    NOT NULL,
    role     TEXT    NOT NULL,
    note     TEXT    NOT NULL,
    links    TEXT    NOT NULL
);

-- Which tasks the AI called outdoor work, for the rain flag (see outdoor.py). about: what it was asked.
CREATE TABLE IF NOT EXISTS outdoor_tasks (
    card_id  INTEGER PRIMARY KEY REFERENCES cards(id) ON DELETE CASCADE,
    about    TEXT    NOT NULL,
    outdoor  INTEGER NOT NULL
);

-- Settings for the whole house, one JSON value per key (weather.py: the weather's place).
CREATE TABLE IF NOT EXISTS app_settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

-- Collections: folders of photos (see collections.py). visibility works like ideas':
-- private (only its owner) or public (everyone with an account).
CREATE TABLE IF NOT EXISTS photo_folders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    visibility  TEXT    NOT NULL DEFAULT 'public' CHECK (visibility IN ('private', 'public')),
    created_by  INTEGER NOT NULL REFERENCES users(id),
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL
);

-- The dashboard accounts whose screensaver rotates a folder. Public folders only.
CREATE TABLE IF NOT EXISTS photo_folder_screens (
    folder_id  INTEGER NOT NULL REFERENCES photo_folders(id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (folder_id, user_id)
);

-- One row per photo; its files are in the photos folder (collections.py).
-- stored_bytes: the original plus Homebase's two copies, what counts against the limit.
CREATE TABLE IF NOT EXISTS photos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    folder_id     INTEGER NOT NULL REFERENCES photo_folders(id) ON DELETE CASCADE,
    name          TEXT    NOT NULL,
    extension     TEXT    NOT NULL,
    mime          TEXT    NOT NULL,
    width         INTEGER NOT NULL,
    height        INTEGER NOT NULL,
    original_bytes INTEGER NOT NULL,
    stored_bytes  INTEGER NOT NULL,
    taken_at      TEXT,
    uploaded_by   INTEGER NOT NULL REFERENCES users(id),
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_photos_folder ON photos (folder_id, taken_at, id);

-- Sliding-window rate limits (see push.py), shared by every worker like login_failures.
CREATE TABLE IF NOT EXISTS rate_events (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    key  TEXT    NOT NULL,
    at   TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rate_events_key
    ON rate_events (key, at);
"""

# People who get the bell for a card's changes besides its owner (see watchers.py).
CARD_WATCHERS_TABLE = """
CREATE TABLE card_watchers (
    card_id     INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    added_by    INTEGER REFERENCES users(id),
    created_at  TEXT    NOT NULL,
    PRIMARY KEY (card_id, user_id)
)
"""

# How long a connection waits for another writer before raising
# "database is locked". Several gunicorn workers share one database file.
BUSY_TIMEOUT_MS = 5000


def connect(database_path: Path) -> sqlite3.Connection:
    """Open a connection with dict-like row access.

    Each request gets its own connection (see app.py); short write
    transactions keep SQLite concurrency simple for a personal app.
    Foreign keys and the busy timeout are per-connection settings in SQLite,
    so they are applied on every connect.
    """
    database_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(database_path), timeout=BUSY_TIMEOUT_MS / 1000)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection):
    """Commit everything in the block together, or nothing if it raises.

    IMMEDIATE takes the write lock up front, so what the block reads can't be
    changed by another worker before it commits. Inside an open transaction it
    joins that one, whose owner commits or rolls back: this lets a scan report
    (automation.py) use the ordinary card and comment functions and still be
    all-or-nothing.
    """
    if conn.in_transaction:
        yield
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _use_wal(conn: sqlite3.Connection) -> None:
    """Switch to WAL, waiting for another worker that is doing the same.

    On a new database SQLite can answer "database is locked" here at once,
    whatever the busy timeout, and a worker that fails to start stops gunicorn.
    """
    deadline = time.monotonic() + BUSY_TIMEOUT_MS / 1000
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as error:
            if "locked" not in str(error) or time.monotonic() > deadline:
                raise
            time.sleep(0.02)


def initialize(database_path: Path) -> None:
    """Create the schema if it does not exist (idempotent).

    Databases created before a column existed get it added via ALTER TABLE,
    so pre-existing data keeps working (e.g. start_date, category).
    """
    conn = connect(database_path)
    try:
        # WAL lets readers proceed while a write is in progress (the default
        # rollback journal blocks them). The setting is stored in the database
        # file, so setting it once at startup covers every later connection.
        _use_wal(conn)
        conn.executescript(SCHEMA)
        # Every gunicorn worker runs this at the same moment. IMMEDIATE takes
        # the write lock before _migrate looks at which columns exist, so a
        # second worker waits and then finds them already added. It also makes
        # the migration all-or-nothing if startup is interrupted. It must come
        # after executescript, which commits any open transaction.
        conn.execute("BEGIN IMMEDIATE")
        _migrate(conn)
        conn.commit()
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns missing from older databases (idempotent)."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(cards)")}
    if "start_date" not in columns:
        conn.execute("ALTER TABLE cards ADD COLUMN start_date TEXT")
    if "category" not in columns:
        conn.execute("ALTER TABLE cards ADD COLUMN category TEXT")
    if "created_by" not in columns:
        conn.execute("ALTER TABLE cards ADD COLUMN created_by INTEGER REFERENCES users(id)")
    if "owner_id" not in columns:
        conn.execute("ALTER TABLE cards ADD COLUMN owner_id INTEGER REFERENCES users(id)")
    if "deleted_at" not in columns:
        # Trash: a deleted card keeps its row (and comments) until purged.
        conn.execute("ALTER TABLE cards ADD COLUMN deleted_at TEXT")
    if "deleted_by" not in columns:
        conn.execute("ALTER TABLE cards ADD COLUMN deleted_by INTEGER REFERENCES users(id)")
    if "archived_at" not in columns:
        # Archive: done cards hidden from the board but kept (see archive.py).
        conn.execute("ALTER TABLE cards ADD COLUMN archived_at TEXT")
    if "archived_by" not in columns:
        conn.execute("ALTER TABLE cards ADD COLUMN archived_by INTEGER REFERENCES users(id)")
    if "epic_id" not in columns:
        conn.execute("ALTER TABLE cards ADD COLUMN epic_id INTEGER REFERENCES epics(id) ON DELETE SET NULL")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cards_epic ON cards (epic_id)")
    if "completed_at" not in columns:
        # When a card last went to Done, and who moved it (Momentum, achievements).
        # Cards already in Done get their last change as an estimate.
        conn.execute("ALTER TABLE cards ADD COLUMN completed_at TEXT")
        conn.execute("UPDATE cards SET completed_at = updated_at WHERE status = 'done'")
    if "completed_by" not in columns:
        conn.execute("ALTER TABLE cards ADD COLUMN completed_by INTEGER REFERENCES users(id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cards_completed ON cards (completed_at) WHERE completed_at IS NOT NULL")

    epic_columns = {row["name"] for row in conn.execute("PRAGMA table_info(epics)")}
    if "archived_at" not in epic_columns:
        conn.execute("ALTER TABLE epics ADD COLUMN archived_at TEXT")
    if "archived_by" not in epic_columns:
        conn.execute("ALTER TABLE epics ADD COLUMN archived_by INTEGER REFERENCES users(id)")

    # The dashboard role (a shared screen). SQLite can't ALTER a CHECK, and rebuilding users would need
    # foreign keys off, which can't change inside this transaction; so the CHECK's text is edited in place,
    # as https://sqlite.org/lang_altertable.html#otheralter describes for constraints existing rows already meet.
    users_sql = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'").fetchone()[0]
    old_check = "CHECK (role IN ('admin', 'user'))"
    if old_check in users_sql:
        schema_version = conn.execute("PRAGMA schema_version").fetchone()[0]
        conn.execute("PRAGMA writable_schema = ON")
        conn.execute("UPDATE sqlite_master SET sql = ? WHERE type = 'table' AND name = 'users'",
                     (users_sql.replace(old_check, "CHECK (role IN ('admin', 'user', 'dashboard'))"),))
        conn.execute(f"PRAGMA schema_version = {schema_version + 1}")
        conn.execute("PRAGMA writable_schema = OFF")

    user_columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
    if "name" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN name TEXT")
    if "email" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN email TEXT")
    if "automation" not in user_columns:
        # On top of the role: may use the Ansible server's jobs (auth.automation_required).
        conn.execute("ALTER TABLE users ADD COLUMN automation INTEGER NOT NULL DEFAULT 0 CHECK (automation IN (0, 1))")

    notification_columns = {row["name"] for row in conn.execute("PRAGMA table_info(notifications)")}
    if "epic_id" not in notification_columns:
        conn.execute("ALTER TABLE notifications ADD COLUMN epic_id INTEGER REFERENCES epics(id) ON DELETE CASCADE")
    if "reminder_id" not in notification_columns:
        conn.execute("ALTER TABLE notifications ADD COLUMN reminder_id INTEGER "
                     "REFERENCES reminders(id) ON DELETE CASCADE")
    if "push_queued_at" not in notification_columns:
        # Everything already in the bell counts as handled, so turning on
        # phone notifications never sends a flood of old ones.
        conn.execute("ALTER TABLE notifications ADD COLUMN push_queued_at TEXT")
        conn.execute("UPDATE notifications SET push_queued_at = created_at")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notifications_push_queue "
                 "ON notifications (push_queued_at) WHERE push_queued_at IS NULL")

    if "actor_key" not in notification_columns:
        # The API key the change came from, when it has a name of its own.
        conn.execute("ALTER TABLE notifications ADD COLUMN actor_key TEXT")

    key_columns = {row["name"] for row in conn.execute("PRAGMA table_info(api_keys)")}
    if "permissions" not in key_columns:
        # NULL: a key from before permissions, which keeps all it could do (see api_keys.py).
        conn.execute("ALTER TABLE api_keys ADD COLUMN permissions TEXT")

    system_columns = {row["name"] for row in conn.execute("PRAGMA table_info(automation_systems)")}
    if "address" not in system_columns:
        conn.execute("ALTER TABLE automation_systems ADD COLUMN address TEXT NOT NULL DEFAULT ''")

    integration_columns = {row["name"] for row in conn.execute("PRAGMA table_info(integrations)")}
    if "api_key_id" not in integration_columns:
        conn.execute("ALTER TABLE integrations ADD COLUMN api_key_id INTEGER REFERENCES api_keys(id) ON DELETE SET NULL")
    if "devices" not in integration_columns:
        conn.execute("ALTER TABLE integrations ADD COLUMN devices TEXT NOT NULL DEFAULT '[]'")
    if "name" not in integration_columns:
        conn.execute("ALTER TABLE integrations ADD COLUMN name TEXT NOT NULL DEFAULT ''")
    if "jobs" not in integration_columns:
        conn.execute("ALTER TABLE integrations ADD COLUMN jobs TEXT NOT NULL DEFAULT '[]'")
    if "asked_at" not in integration_columns:
        conn.execute("ALTER TABLE integrations ADD COLUMN asked_at TEXT NOT NULL DEFAULT ''")
    if "scripts" not in integration_columns:   # the version of the scripts on the Ansible server; 0: from before versions
        conn.execute("ALTER TABLE integrations ADD COLUMN scripts INTEGER NOT NULL DEFAULT 0")

    if "hosts" not in integration_columns:   # JSON: {name: address}, the Ansible server's inventory as its checker last sent it
        conn.execute("ALTER TABLE integrations ADD COLUMN hosts TEXT NOT NULL DEFAULT '{}'")
    if "follows" not in integration_columns:
        # A host in that Ansible server's inventory: this integration's address is always the one it has there.
        conn.execute("ALTER TABLE integrations ADD COLUMN follows TEXT NOT NULL DEFAULT ''")
        conn.execute("ALTER TABLE integrations ADD COLUMN follows_id INTEGER REFERENCES integrations(id) ON DELETE SET NULL")

    if "found" not in integration_columns:
        # What a look at the Ansible server found (integrations.look): JSON, '' while waiting. Its one-time key, and when that was made.
        conn.execute("ALTER TABLE integrations ADD COLUMN found TEXT NOT NULL DEFAULT ''")
        conn.execute("ALTER TABLE integrations ADD COLUMN look_key_id INTEGER REFERENCES api_keys(id) ON DELETE SET NULL")
        conn.execute("ALTER TABLE integrations ADD COLUMN look_at TEXT NOT NULL DEFAULT ''")

    request_columns = {row["name"] for row in conn.execute("PRAGMA table_info(integration_requests)")}
    if "steps" not in request_columns:   # JSON: the steps it has started, [{"step", "at"}]
        conn.execute("ALTER TABLE integration_requests ADD COLUMN steps TEXT NOT NULL DEFAULT '[]'")
    if "preview_id" not in request_columns:
        # NULL: a preview. Otherwise a real run, and the preview someone approved (which may be forgotten by now).
        conn.execute("ALTER TABLE integration_requests ADD COLUMN preview_id INTEGER")
    if "batch" not in request_columns:
        # Asked, or approved, together: the id of the first of them. NULL: by itself.
        conn.execute("ALTER TABLE integration_requests ADD COLUMN batch INTEGER")

    run_columns = {row["name"] for row in conn.execute("PRAGMA table_info(integration_runs)")}
    if "expected" not in run_columns:
        conn.execute("ALTER TABLE integration_runs ADD COLUMN expected TEXT NOT NULL DEFAULT ''")
    if "late" not in run_columns:
        conn.execute("ALTER TABLE integration_runs ADD COLUMN late INTEGER NOT NULL DEFAULT 0")
    if "report" not in run_columns:
        conn.execute("ALTER TABLE integration_runs ADD COLUMN report TEXT NOT NULL DEFAULT ''")

    reminder_columns = {row["name"] for row in conn.execute("PRAGMA table_info(reminders)")}
    if "repeat" not in reminder_columns:
        conn.execute("ALTER TABLE reminders ADD COLUMN repeat TEXT "
                     "CHECK (repeat IN ('daily', 'weekly', 'monthly', 'yearly'))")
    if "repeat_from" not in reminder_columns:
        conn.execute("ALTER TABLE reminders ADD COLUMN repeat_from TEXT")
    if "card_id" not in reminder_columns:
        conn.execute("ALTER TABLE reminders ADD COLUMN card_id INTEGER REFERENCES cards(id) ON DELETE SET NULL")
    for column in ("last_done_at", "last_done_on"):
        if column not in reminder_columns:
            conn.execute(f"ALTER TABLE reminders ADD COLUMN {column} TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_reminders_card ON reminders (card_id)")

    # Card watchers (see watchers.py). Created here rather than in SCHEMA so the
    # first start after the upgrade can tell it is new: creators then watch
    # their open cards, as they do every card they create from now on.
    has_watchers = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'card_watchers'").fetchone()
    if not has_watchers:
        conn.execute(CARD_WATCHERS_TABLE)
        conn.execute(
            """
            INSERT INTO card_watchers (card_id, user_id, added_by, created_at)
            SELECT id, created_by, created_by, COALESCE(created_at, updated_at, ?) FROM cards
            WHERE created_by IN (SELECT id FROM users) AND deleted_at IS NULL AND archived_at IS NULL
            """,
            (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),),
        )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_card_watchers_user ON card_watchers (user_id)")

    # Ideas started as an epic (see ideas.py), added after the ideas table.
    idea_columns = {row["name"] for row in conn.execute("PRAGMA table_info(ideas)")}
    if "epic_id" not in idea_columns:
        conn.execute("ALTER TABLE ideas ADD COLUMN epic_id INTEGER REFERENCES epics(id) ON DELETE SET NULL")

    category_columns = {row["name"] for row in conn.execute("PRAGMA table_info(categories)")}
    if "color" not in category_columns:
        conn.execute("ALTER TABLE categories ADD COLUMN color TEXT NOT NULL DEFAULT 'indigo'")
