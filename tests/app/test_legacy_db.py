"""Adopting a database from before the rename (kanban.db -> homebase.db)."""
import sqlite3

from homebase import config, database
from homebase.app import create_app


def make_db(path, title):
    conn = sqlite3.connect(path)
    conn.execute('PRAGMA journal_mode = WAL')
    conn.execute('CREATE TABLE marker (title TEXT)')
    conn.execute('INSERT INTO marker VALUES (?)', (title,))
    conn.commit()
    return conn   # left open, so the -wal and -shm files exist


def titles(path):
    conn = sqlite3.connect(path)
    try:
        return [r[0] for r in conn.execute('SELECT title FROM marker')]
    finally:
        conn.close()


def test_renames_old_database_and_its_log(tmp_path):
    held = make_db(tmp_path / 'kanban.db', 'from kanban')
    # Copy the files while the WAL holds the data, as after a crash.
    assert (tmp_path / 'kanban.db-wal').exists()
    assert database.adopt_legacy_db(tmp_path / 'homebase.db') is True
    held.close()
    assert not (tmp_path / 'kanban.db').exists()
    assert not (tmp_path / 'kanban.db-wal').exists()
    assert titles(tmp_path / 'homebase.db') == ['from kanban']


def test_leaves_an_existing_homebase_db_alone(tmp_path):
    make_db(tmp_path / 'kanban.db', 'old').close()
    make_db(tmp_path / 'homebase.db', 'new').close()
    assert database.adopt_legacy_db(tmp_path / 'homebase.db') is False
    assert titles(tmp_path / 'homebase.db') == ['new']
    assert (tmp_path / 'kanban.db').exists()


def test_nothing_to_adopt(tmp_path):
    assert database.adopt_legacy_db(tmp_path / 'homebase.db') is False
    assert not (tmp_path / 'homebase.db').exists()


def test_only_for_the_default_name(tmp_path):
    make_db(tmp_path / 'kanban.db', 'old').close()
    assert database.adopt_legacy_db(tmp_path / 'custom.db') is False
    assert (tmp_path / 'kanban.db').exists()


def test_create_app_keeps_the_old_boards_data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    old = create_app(tmp_path / 'kanban.db')
    old.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')

    create_app(tmp_path / 'homebase.db')
    assert not (tmp_path / 'kanban.db').exists()
    conn = database.connect(tmp_path / 'homebase.db')
    try:
        assert [r['username'] for r in conn.execute('SELECT username FROM users')] == ['admin']
    finally:
        conn.close()
