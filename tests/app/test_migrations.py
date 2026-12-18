"""Schema migrations when workers start together or a startup is interrupted."""
import multiprocessing
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from homebase import config, database
from homebase.app import create_app

# Columns that databases from before epics, the archive and profiles lack.
NEWER_COLUMNS = {
    'cards': {'archived_at', 'archived_by', 'epic_id'},
    'users': {'name', 'email'},
    'notifications': {'epic_id', 'reminder_id', 'actor_key'},
    'api_keys': {'permissions'},
    'categories': {'color'},
    'integration_runs': {'expected', 'late'},
    'epics': {'archived_at', 'archived_by'},
    'reminders': {'card_id', 'repeat', 'repeat_from'},
}
# Tables made by the schema script, which runs before the migration.
NEWER_TABLES = {'automation_findings', 'automation_sources'}


def columns(path, table):
    conn = sqlite3.connect(path)
    try:
        return {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}
    finally:
        conn.close()


def build_old_database(path):
    database.initialize(path)
    conn = sqlite3.connect(path)
    conn.execute('DROP INDEX idx_cards_epic')
    conn.execute('DROP INDEX idx_reminders_card')
    for table in NEWER_TABLES:
        conn.execute(f'DROP TABLE {table}')
    for table, names in NEWER_COLUMNS.items():
        for name in names:
            conn.execute(f'ALTER TABLE {table} DROP COLUMN {name}')
    conn.execute("INSERT INTO cards (title, status, created_at, updated_at) VALUES ('Old card', 'todo', 'now', 'now')")
    conn.commit()
    conn.close()


def tables(path):
    conn = sqlite3.connect(path)
    try:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        conn.close()


def start_worker(path, barrier, results):
    barrier.wait(timeout=30)
    try:
        database.initialize(path)
        results.put('ok')
    except Exception as exc:
        results.put(repr(exc))


def test_workers_starting_together_migrate_an_old_database_once(tmp_path):
    # Separate processes, forked like gunicorn's workers. Several rounds,
    # because a single one can miss the race.
    ctx = multiprocessing.get_context('fork')
    for attempt in range(10):
        path = tmp_path / f'old-{attempt}.db'
        build_old_database(path)
        barrier, results = ctx.Barrier(2), ctx.Queue()
        workers = [ctx.Process(target=start_worker, args=(path, barrier, results)) for _ in range(2)]
        for worker in workers:
            worker.start()
        outcomes = [results.get(timeout=30) for _ in workers]
        for worker in workers:
            worker.join(timeout=30)

        assert outcomes == ['ok', 'ok']
        for table, names in NEWER_COLUMNS.items():
            assert names <= columns(path, table)
        assert NEWER_TABLES <= tables(path)
        conn = sqlite3.connect(path)
        assert conn.execute('SELECT title FROM cards').fetchall() == [('Old card',)]
        conn.close()


def test_interrupted_migration_leaves_no_partial_columns(tmp_path, monkeypatch):
    path = tmp_path / 'old.db'
    build_old_database(path)
    migrate = database._migrate

    def interrupted(conn):
        migrate(conn)
        raise RuntimeError('stopped')

    with monkeypatch.context() as patch:
        patch.setattr(database, '_migrate', interrupted)
        with pytest.raises(RuntimeError):
            database.initialize(path)
    for table, names in NEWER_COLUMNS.items():
        assert not names & columns(path, table)

    database.initialize(path)
    for table, names in NEWER_COLUMNS.items():
        assert names <= columns(path, table)
    assert NEWER_TABLES <= tables(path)


@pytest.mark.parametrize('missing', ['deleted_by', 'archived_by'])
def test_half_added_column_pair_is_completed(tmp_path, monkeypatch, missing):
    """Earlier versions could be stopped between the two columns of a pair."""
    path = tmp_path / 'half.db'
    database.initialize(path)
    conn = sqlite3.connect(path)
    conn.execute(f'ALTER TABLE cards DROP COLUMN {missing}')
    conn.execute("INSERT INTO cards (title, status, created_at, updated_at) VALUES ('Old card', 'todo', 'now', 'now')")
    conn.commit()
    conn.close()

    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    create_app(path)

    assert missing in columns(path, 'cards')
    conn = sqlite3.connect(path)
    assert conn.execute(f'SELECT title, {missing} FROM cards').fetchall() == [('Old card', None)]
    conn.close()


def test_workers_can_set_up_a_new_database_at_the_same_moment(tmp_path):
    """Switching a new database to WAL ignores SQLite's busy timeout."""
    script = (
        'import sys, time, pathlib\n'
        'from homebase import database\n'
        'for path in sys.argv[2:]:\n'
        '    while time.time() < float(sys.argv[1]) + 0.02 * sys.argv.index(path): pass\n'
        '    database.initialize(pathlib.Path(path))\n')
    paths = [str(tmp_path / f'{n}.db') for n in range(40)]
    start = str(time.time() + 2)
    workers = [subprocess.Popen([sys.executable, '-c', script, start, *paths], text=True,
                                cwd=Path(__file__).resolve().parents[2], stderr=subprocess.PIPE)
               for _ in range(2)]
    for worker in workers:
        _, errors = worker.communicate(timeout=60)
        assert worker.returncode == 0, errors
