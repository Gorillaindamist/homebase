"""SQLite connection handling and schema initialization.

All card queries live in cards.py; this module only manages connections and
the schema. Timestamps are ISO-8601 UTC strings so the schema carries over
to PostgreSQL later without data conversion.
"""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    status      TEXT    NOT NULL,
    position    INTEGER NOT NULL DEFAULT 0,
    priority    TEXT,
    due_date    TEXT,
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cards_status_position
    ON cards (status, position);
"""


def connect(database_path: Path) -> sqlite3.Connection:
    """Open a connection with dict-like row access.

    Each request gets its own connection (see app.py); short write
    transactions keep SQLite concurrency simple for a personal app.
    """
    database_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(database_path))
    conn.row_factory = sqlite3.Row
    return conn


def initialize(database_path: Path) -> None:
    """Create the schema if it does not exist (idempotent)."""
    conn = connect(database_path)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()
