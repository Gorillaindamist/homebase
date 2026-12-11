"""Finished cards are recorded (when, by whom), and Momentum counts them per day."""
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from helpers import add_user, admin_session, bearer, key_for
from homebase import database
from homebase.app import create_app
from homebase.features.achievements import log_completions
from homebase.features.momentum import momentum

ZONE = ZoneInfo('America/New_York')


@pytest.fixture
def ctx(make_app):
    app = make_app(TIMEZONE='America/New_York')
    admin = admin_session(app)
    alice = add_user(app, admin, 'alice')
    return app, app.test_client(use_cookies=False), bearer(key_for(app, 'admin')), alice


def new(client, h, **fields):
    return client.post('/api/cards', json={'title': 't', **fields}, headers=h).json


def row(app, card_id):
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        return dict(conn.execute('SELECT completed_at, completed_by FROM cards WHERE id = ?', (card_id,)).fetchone())
    finally:
        conn.close()


def test_done_records_when_and_who_and_leaving_done_clears_it(ctx):
    app, client, admin, alice = ctx
    dragged = new(client, admin)
    client.patch(f'/api/cards/{dragged["id"]}', json={'status': 'done', 'position': 0}, headers=bearer(alice['key']))
    assert row(app, dragged['id'])['completed_by'] == alice['id'] and row(app, dragged['id'])['completed_at']
    # Reordering inside Done keeps the first time.
    before = row(app, dragged['id'])
    client.patch(f'/api/cards/{dragged["id"]}', json={'position': 0}, headers=admin)
    assert row(app, dragged['id']) == before
    client.patch(f'/api/cards/{dragged["id"]}', json={'status': 'todo', 'position': 0}, headers=admin)
    assert row(app, dragged['id']) == {'completed_at': None, 'completed_by': None}

    edited = new(client, admin)
    client.put(f'/api/cards/{edited["id"]}', json={'status': 'done'}, headers=admin)
    assert row(app, edited['id'])['completed_by'] == 1

    made_done = new(client, admin, status='done')
    assert row(app, made_done['id'])['completed_by'] == 1 and row(app, made_done['id'])['completed_at']


def test_credit_goes_to_the_owner_else_the_mover(ctx):
    app, client, admin, alice = ctx
    owned = new(client, admin, owner=alice['id'])
    unowned = new(client, admin, owner=None)
    for card in (owned, unowned):
        client.patch(f'/api/cards/{card["id"]}', json={'status': 'done', 'position': 0}, headers=admin)
    trashed = new(client, admin, owner=alice['id'], status='done')
    client.delete(f'/api/cards/{trashed["id"]}', headers=admin)
    assert client.get('/api/home/momentum', headers=bearer(alice['key'])).json['total'] == 2   # trashed still counts
    assert client.get('/api/home/momentum', headers=admin).json['total'] == 1


def test_days_and_the_same_point_last_week(ctx):
    app, client, admin, _alice = ctx
    conn = database.connect(app.config['DATABASE_PATH'])
    # Thursday 2026-12-10, 15:00 in New York (20:00 UTC).
    now = datetime(2026, 12, 10, 15, 0, tzinfo=ZONE)
    stamps = [
        '2026-12-07T15:00:00Z',   # Mon
        '2026-12-08T04:30:00Z',   # Mon 23:30 local, though Tue in UTC
        '2026-12-10T13:00:00Z',   # Thu
        '2026-12-03T19:00:00Z',   # last Thu, before this point: counts for last week
        '2026-12-03T21:00:00Z',   # last Thu, after this point: doesn't
        '2026-11-30T05:30:00Z',   # last Mon 00:30 local
        '2026-11-30T04:30:00Z',   # last Sun 23:30 local: too old
    ]
    for stamp in stamps:
        conn.execute("INSERT INTO cards (title, status, created_at, updated_at, owner_id, completed_at) "
                     "VALUES ('t', 'done', ?, ?, 1, ?)", (stamp, stamp, stamp))
    conn.commit()
    result = momentum(conn, 1, now)
    conn.close()
    assert result['days'] == [2, 0, 0, 1, 0, 0, 0]
    assert result['today'] == 3
    assert (result['total'], result['last_week_so_far'], result['change_percent']) == (3, 2, 50)


def test_no_change_percent_without_last_week(ctx):
    app, client, admin, _alice = ctx
    new(client, admin, status='done')
    result = client.get('/api/home/momentum', headers=admin).json
    assert result['total'] == 1 and result['change_percent'] is None


def test_upgrade_estimates_cards_already_done(tmp_path, monkeypatch):
    """A 1.3.0 database: no completion columns, no accomplishments log."""
    path = tmp_path / 'old.db'
    database.initialize(path)
    conn = sqlite3.connect(path)
    conn.execute('DROP TABLE accomplishments')
    conn.execute('DROP INDEX idx_cards_completed')
    conn.execute('ALTER TABLE cards DROP COLUMN completed_at')
    conn.execute('ALTER TABLE cards DROP COLUMN completed_by')
    conn.execute("INSERT INTO cards (title, status, created_at, updated_at) VALUES ('a', 'done', 'x', '2026-12-01T10:00:00Z')")
    conn.execute("INSERT INTO cards (title, status, created_at, updated_at) VALUES ('b', 'todo', 'x', '2026-12-01T10:00:00Z')")
    conn.commit()
    conn.close()
    from homebase import config
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    create_app(path)
    conn = sqlite3.connect(path)
    assert conn.execute('SELECT title, completed_at, completed_by FROM cards ORDER BY title').fetchall() == [
        ('a', '2026-12-01T10:00:00Z', None), ('b', None, None)]
    conn.close()
    conn = database.connect(path)   # the log is filled from what's already Done the first time it's read
    log_completions(conn)
    assert [tuple(r) for r in conn.execute('SELECT kind, ref_id, at FROM accomplishments')] == [
        ('card', 1, '2026-12-01T10:00:00Z')]
    conn.close()
