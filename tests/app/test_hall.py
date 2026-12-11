"""Finished epics (every card Done): finish time, who, duration, and the list achievements count from."""
import pytest

from helpers import admin_session, add_user, bearer, key_for
from homebase import database
from homebase.features.epics import list_accomplished


@pytest.fixture
def ctx(app):
    client = app.test_client(use_cookies=False)
    admin = bearer(key_for(app, 'admin'))
    alice = add_user(app, admin_session(app), 'alice')
    return app, client, admin, alice


def card(client, h, epic, **fields):
    return client.post('/api/cards', json={'title': 't', 'epic': epic, **fields}, headers=h).json


def epic_by_id(client, h, epic_id):
    return client.get(f'/api/epics/{epic_id}', headers=h).json


def accomplished(app):
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        return list_accomplished(conn)
    finally:
        conn.close()


def test_finished_only_when_every_card_is_done(ctx):
    app, client, admin, alice = ctx
    epic = client.post('/api/epics', json={'title': 'Homelab'}, headers=admin).json['id']
    assert epic_by_id(client, admin, epic)['finished_at'] is None   # no cards yet
    first = card(client, admin, epic, status='done')
    second = card(client, admin, epic)
    assert epic_by_id(client, admin, epic)['finished_at'] is None
    client.patch(f'/api/cards/{second["id"]}', json={'status': 'done', 'position': 0}, headers=bearer(alice['key']))
    done = epic_by_id(client, admin, epic)
    assert done['finished_at'] and done['finished_by'] == alice['id'] and done['duration_days'] == 1
    assert [e['id'] for e in accomplished(app)] == [epic]
    # Reopening a card makes it unfinished again.
    client.patch(f'/api/cards/{first["id"]}', json={'status': 'todo', 'position': 0}, headers=admin)
    assert epic_by_id(client, admin, epic)['finished_at'] is None
    assert accomplished(app) == []


def test_a_trashed_open_card_does_not_block_it(ctx):
    _app, client, admin, _alice = ctx
    epic = client.post('/api/epics', json={'title': 'E'}, headers=admin).json['id']
    card(client, admin, epic, status='done')
    stray = card(client, admin, epic)
    client.delete(f'/api/cards/{stray["id"]}', headers=admin)
    assert epic_by_id(client, admin, epic)['finished_at']


def test_duration_from_start_date_else_creation_and_archived_epics_count(ctx):
    app, client, admin, _alice = ctx
    early = client.post('/api/epics', json={'title': 'Early', 'start_date': '2026-11-01'}, headers=admin).json['id']
    late = client.post('/api/epics', json={'title': 'Late'}, headers=admin).json['id']
    a = card(client, admin, early, status='done')
    b = card(client, admin, late, status='done')
    conn = database.connect(app.config['DATABASE_PATH'])
    conn.execute("UPDATE cards SET completed_at = '2026-11-17T12:00:00Z' WHERE id = ?", (a['id'],))
    conn.execute("UPDATE cards SET completed_at = '2026-12-01T12:00:00Z' WHERE id = ?", (b['id'],))
    conn.execute("UPDATE epics SET created_at = '2026-11-20T12:00:00Z' WHERE id = ?", (late,))
    conn.commit()
    conn.close()
    assert client.post(f'/api/epics/{early}/archive', headers=admin).status_code == 200
    hall = accomplished(app)
    assert [(e['title'], e['duration_days']) for e in hall] == [('Late', 11), ('Early', 16)]   # latest first
    assert hall[1]['archived_at']
