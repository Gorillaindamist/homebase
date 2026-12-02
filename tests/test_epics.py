"""Epics: anyone creates/edits, admins delete, cards link to one epic."""
import json
import sqlite3

import pytest

from helpers import admin_session, bearer
from homebase import config, database
from homebase.app import create_app
from homebase.features.auth import create_api_key


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    app = create_app(tmp_path / 'test.db')
    app.config['TESTING'] = True
    result = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
    assert result.exit_code == 0, result.output
    return app


def key_for(app, username):
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        user = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        return create_api_key(conn, user['id'], username)[0]
    finally:
        conn.close()


@pytest.fixture
def people(app):
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    out = {'admin': {'key': admin, 'id': 1}}
    for name in ('alice', 'claude'):
        created = client.post('/api/users', headers=bearer(admin),
                              json={'username': name, 'password': 'a-secure-password', 'role': 'user'})
        out[name] = {'key': key_for(app, name), 'id': created.json['id']}
    return client, out


def h(who):
    return bearer(who['key'])


def test_any_user_creates_and_edits_but_only_admins_delete(app, people):
    client, p = people
    created = client.post('/api/epics', json={'title': 'Garage remodel'}, headers=h(p['claude']))
    assert created.status_code == 201
    epic = created.json
    assert (epic['status'], epic['owner_name'], epic['creator_name']) == ('open', 'claude', 'claude')
    assert epic['color'] in config.CATEGORY_COLORS
    assert (epic['card_count'], epic['done_count']) == (0, 0)

    edited = client.put(f"/api/epics/{epic['id']}", json={'description': 'Shelves and lights', 'due_date': '2026-12-20'},
                        headers=h(p['alice']))
    assert edited.status_code == 200 and edited.json['due_date'] == '2026-12-20'

    assert client.delete(f"/api/epics/{epic['id']}", headers=h(p['alice'])).status_code == 403
    assert client.delete(f"/api/epics/{epic['id']}", headers=h(p['claude'])).status_code == 403
    assert client.get(f"/api/epics/{epic['id']}", headers=h(p['alice'])).status_code == 200
    assert client.delete(f"/api/epics/{epic['id']}", headers=h(p['admin'])).status_code == 204
    assert client.get(f"/api/epics/{epic['id']}", headers=h(p['alice'])).status_code == 404


def test_epic_validation(app, people):
    client, p = people
    bad = [
        {},                                                    # title required
        {'title': 'x' * 201},
        {'title': 'E', 'color': 'chartreuse'},
        {'title': 'E', 'status': 'archived'},
        {'title': 'E', 'owner': 999},
        {'title': 'E', 'due_date': '2026-13-01'},
        {'title': 'E', 'start_date': '2026-12-10', 'due_date': '2026-12-01'},
    ]
    for body in bad:
        assert client.post('/api/epics', json=body, headers=h(p['alice'])).status_code == 400, body
    epic = client.post('/api/epics', json={'title': 'E'}, headers=h(p['alice'])).json
    assert client.put(f"/api/epics/{epic['id']}", json={'nope': 1}, headers=h(p['alice'])).status_code == 400
    assert client.put(f"/api/epics/{epic['id']}", json={}, headers=h(p['alice'])).status_code == 400
    assert client.put('/api/epics/999', json={'title': 'x'}, headers=h(p['alice'])).status_code == 404


def test_cards_link_to_an_epic_and_progress_counts_done(app, people):
    client, p = people
    epic = client.post('/api/epics', json={'title': 'Garage', 'color': 'teal'}, headers=h(p['alice'])).json
    ids = [client.post('/api/cards', json={'title': f'Step {i}', 'epic': epic['id']}, headers=h(p['claude'])).json['id']
           for i in range(3)]
    card = client.get(f'/api/cards/{ids[0]}', headers=h(p['alice'])).json
    assert (card['epic_id'], card['epic_title']) == (epic['id'], 'Garage')

    client.put(f'/api/cards/{ids[0]}', json={'status': 'done'}, headers=h(p['claude']))
    client.patch(f'/api/cards/{ids[1]}', json={'status': 'done', 'position': 0}, headers=h(p['claude']))
    got = client.get(f"/api/epics/{epic['id']}", headers=h(p['alice'])).json
    assert (got['card_count'], got['done_count']) == (3, 2)

    # Attach an existing card, then detach one.
    loose = client.post('/api/cards', json={'title': 'Loose'}, headers=h(p['alice'])).json
    assert client.put(f"/api/cards/{loose['id']}", json={'epic': epic['id']}, headers=h(p['alice'])).json['epic_id'] == epic['id']
    assert client.put(f'/api/cards/{ids[2]}', json={'epic': None}, headers=h(p['alice'])).json['epic_id'] is None
    got = client.get(f"/api/epics/{epic['id']}", headers=h(p['alice'])).json
    assert got['card_count'] == 3
    # Other edits leave the epic alone.
    assert client.put(f'/api/cards/{ids[0]}', json={'title': 'Renamed'}, headers=h(p['alice'])).json['epic_id'] == epic['id']

    for body in ({'title': 'x', 'epic': 999}, {'title': 'x', 'epic': 'Garage'}, {'title': 'x', 'epic': True}):
        assert client.post('/api/cards', json=body, headers=h(p['alice'])).status_code == 400


def test_deleting_an_epic_keeps_its_cards(app, people):
    client, p = people
    epic = client.post('/api/epics', json={'title': 'Doomed'}, headers=h(p['alice'])).json
    card = client.post('/api/cards', json={'title': 'Survivor', 'epic': epic['id']}, headers=h(p['alice'])).json
    assert client.delete(f"/api/epics/{epic['id']}", headers=h(p['admin'])).status_code == 204
    after = client.get(f"/api/cards/{card['id']}", headers=h(p['alice'])).json
    assert after['title'] == 'Survivor' and after['epic_id'] is None and after['epic_title'] is None
    assert client.delete(f"/api/epics/{epic['id']}", headers=h(p['admin'])).status_code == 404


def test_list_order_open_by_due_date_then_done(app, people):
    client, p = people
    for title, extra in (('Later', {'due_date': '2027-02-01'}), ('Undated', {}),
                         ('Soon', {'due_date': '2026-12-05'}), ('Finished', {'status': 'done'})):
        client.post('/api/epics', json={'title': title, **extra}, headers=h(p['alice']))
    assert [e['title'] for e in client.get('/api/epics', headers=h(p['alice'])).json] == \
        ['Soon', 'Later', 'Undated', 'Finished']


def test_new_epics_get_distinct_colors(app, people):
    client, p = people
    colors = [client.post('/api/epics', json={'title': f'E{i}'}, headers=h(p['alice'])).json['color']
              for i in range(len(config.CATEGORY_COLORS))]
    assert sorted(colors) == sorted(config.CATEGORY_COLORS)


def test_epic_owner_is_notified(app, people):
    client, p = people
    client.post('/api/epics', json={'title': 'Mine'}, headers=h(p['alice']))           # owner = creator: no bell
    epic = client.post('/api/epics', json={'title': 'For you', 'owner': p['alice']['id']}, headers=h(p['claude'])).json
    client.put(f"/api/epics/{epic['id']}", json={'description': 'more'}, headers=h(p['claude']))  # owner unchanged
    items = client.get('/api/notifications', headers=h(p['alice'])).json['items']
    assert [(i['kind'], i['actor'], i['epic_title'], i['epic_id']) for i in items] == \
        [('epic_assigned', 'claude', 'For you', epic['id'])]
    # Deleting the epic removes the notification.
    client.delete(f"/api/epics/{epic['id']}", headers=h(p['admin']))
    assert client.get('/api/notifications', headers=h(p['alice'])).json['items'] == []


def test_epics_are_in_the_activity_log(app, people):
    client, p = people
    epic = client.post('/api/epics', json={'title': 'Logged'}, headers=h(p['claude'])).json
    card = client.post('/api/cards', json={'title': 'C', 'epic': epic['id']}, headers=h(p['claude'])).json
    client.put(f"/api/epics/{epic['id']}", json={'status': 'done'}, headers=h(p['alice']))
    client.put(f"/api/epics/{epic['id']}", json={'status': 'done'}, headers=h(p['alice']))   # no-op
    client.delete(f"/api/epics/{epic['id']}", headers=h(p['admin']))
    log = [json.loads(l) for l in app.config['ACTIVITY_LOG_PATH'].read_text().splitlines()]
    epic_log = [e for e in log if e['action'].startswith('epic.')]
    assert [(e['action'], e['user']) for e in epic_log] == [
        ('epic.create', 'claude'), ('epic.update', 'alice'), ('epic.delete', 'admin')]
    assert epic_log[1]['changes'] == {'status': ['open', 'done']}
    assert epic_log[2]['unlinked_cards'] == [card['id']] and epic_log[2]['epic']['title'] == 'Logged'
    card_create = [e for e in log if e['action'] == 'card.create'][0]
    assert card_create['changes']['epic_title'] == [None, 'Logged']


def test_migration_adds_epic_columns_to_old_database(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    path = tmp_path / 'old.db'
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE cards (id INTEGER PRIMARY KEY, title TEXT, description TEXT, status TEXT, "
                 "position INTEGER, priority TEXT, category TEXT, start_date TEXT, due_date TEXT, "
                 "created_by INTEGER, owner_id INTEGER, created_at TEXT, updated_at TEXT)")
    conn.execute("INSERT INTO cards (title, description, status, position, created_at, updated_at) "
                 "VALUES ('Old card', '', 'todo', 0, 'x', 'x')")
    conn.execute("CREATE TABLE notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                 "actor_id INTEGER, kind TEXT NOT NULL, card_id INTEGER, comment_id INTEGER, detail TEXT, "
                 "created_at TEXT NOT NULL, read_at TEXT)")
    conn.commit()
    conn.close()

    create_app(path)
    create_app(path)   # twice is harmless

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        assert 'epic_id' in {r['name'] for r in conn.execute('PRAGMA table_info(cards)')}
        assert 'epic_id' in {r['name'] for r in conn.execute('PRAGMA table_info(notifications)')}
        assert conn.execute('SELECT title, epic_id FROM cards').fetchone()[:] == ('Old card', None)
    finally:
        conn.close()
