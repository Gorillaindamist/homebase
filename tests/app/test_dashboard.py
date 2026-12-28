"""Dashboard accounts: a shared screen (the kitchen tablet) that shows the household, read-only."""
import sqlite3
from datetime import datetime

import pytest

from helpers import PASSWORD, add_user, admin_session, bearer, sign_in
from homebase import database
from homebase.features import dashboard

NOW = datetime(2026, 12, 18, 9, 0)


@pytest.fixture
def house(make_app):
    app = make_app()
    admin = admin_session(app)
    alice = add_user(app, admin, 'alice')
    kitchen = add_user(app, admin, 'kitchen', role='dashboard')
    return app, admin, alice, kitchen


def make_card(app, who, **fields):
    response = app.test_client(use_cookies=False).post('/api/cards', headers=bearer(who), json={'status': 'todo', **fields})
    assert response.status_code == 201, response.json
    return response.json


@pytest.mark.parametrize('roles', ["'user'", "'user', 'dashboard'"])
def test_an_old_database_takes_the_newer_roles(tmp_path, roles):
    path = tmp_path / 'old.db'
    database.initialize(path)
    conn = sqlite3.connect(path)
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'users'").fetchone()[0]
    conn.execute('ALTER TABLE users RENAME TO users_new')   # rebuild users with the old CHECK
    old = sql.replace("'user', 'dashboard', 'automation'", roles)
    assert old != sql
    conn.execute(old)
    conn.execute('DROP TABLE users_new')
    conn.commit()
    conn.close()
    database.initialize(path)
    conn = sqlite3.connect(path)
    conn.execute("INSERT INTO users (username, password_hash, role, created_at) VALUES ('kitchen', 'x', 'dashboard', 'now'), ('olivia', 'x', 'automation', 'now')")
    assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO users (username, password_hash, role, created_at) VALUES ('x', 'x', 'boss', 'now')")
    conn.close()


def test_it_sees_only_the_dashboard(house):
    app, _admin, _alice, _kitchen = house
    screen = sign_in(app, 'kitchen', PASSWORD)
    assert b'dash-people' in screen.get('/').data
    for allowed in ('/api/dashboard', '/api/weather', '/api/auth/me'):
        assert screen.get(allowed).status_code == 200, allowed
    for refused in ('/api/cards', '/api/reminders', '/api/ideas', '/api/users/active', '/api/notifications', '/api/preferences'):
        assert screen.get(refused).status_code == 403, refused
    assert screen.post('/api/cards', json={'title': 'x', 'status': 'todo'}).status_code == 403
    assert screen.patch('/api/auth/me', json={'name': 'Kitchen'}).status_code == 403
    assert screen.post('/api/auth/logout').status_code == 204


def test_it_cant_use_api_keys(house):
    app, admin, _alice, kitchen = house
    assert app.test_client().get('/api/dashboard', headers=bearer(kitchen['key'])).status_code == 403
    made = app.test_client(use_cookies=False).post(f"/api/users/{kitchen['id']}/api-keys", headers=admin, json={'name': 'k2'})
    assert made.status_code == 400 and 'dashboard' in made.json['error']


def test_it_isnt_a_person(house):
    app, admin, alice, kitchen = house
    client = app.test_client(use_cookies=False)
    assert 'kitchen' not in [u['username'] for u in client.get('/api/users/active', headers=bearer(alice['key'])).json]
    refused = client.post('/api/cards', headers=bearer(alice['key']), json={'title': 'x', 'status': 'todo', 'owner': kitchen['id']})
    assert refused.status_code == 400
    card = make_card(app, alice['key'], title='Hang shelves')
    watched = client.post(f"/api/cards/{card['id']}/watchers", headers=bearer(alice['key']), json={'user_id': kitchen['id']})
    assert watched.status_code in (400, 404)
    client.post(f"/api/cards/{card['id']}/comments", headers=bearer(alice['key']), json={'body': 'Hey @kitchen'})
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        assert conn.execute('SELECT COUNT(*) FROM notifications WHERE user_id = ?', (kitchen['id'],)).fetchone()[0] == 0
    finally:
        conn.close()
    assert 'kitchen' in [u['username'] for u in client.get('/api/users', headers=admin).json]   # admins still manage it


def test_today_for_everyone(house):
    app, _admin, alice, _kitchen = house
    make_card(app, alice['key'], title='Overdue', due_date='2026-12-10', owner=alice['id'])
    make_card(app, alice['key'], title='This week', due_date='2026-12-22', owner=alice['id'])
    make_card(app, alice['key'], title='Next month', due_date='2027-01-20', owner=alice['id'])
    make_card(app, alice['key'], title='Started, no date', status='in_progress', owner=alice['id'])
    make_card(app, alice['key'], title='Anyone, today', due_date='2026-12-18', owner=None)
    make_card(app, alice['key'], title='Done', status='done', due_date='2026-12-18', owner=alice['id'])
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        today = dashboard.today_for_everyone(conn, NOW)
    finally:
        conn.close()
    assert today['date'] == '2026-12-18'
    assert [(p['name'], [t['title'] for t in p['tasks']]) for p in today['people']] == [
        ('alice', ['Overdue', 'This week', 'Started, no date']),
        (None, ['Anyone, today']),
    ]
    assert today['people'][0]['tasks'][2]['started'] is True


def test_a_note_from_the_screen_is_everyones_to_pick_up(house):
    app, _admin, alice, kitchen = house
    screen = sign_in(app, 'kitchen', PASSWORD)
    left = screen.post('/api/dashboard/notes', json={'title': 'Out of milk', 'private': True})
    assert left.status_code == 201 and left.json['private'] is False and left.json['everyones'] is True
    client = app.test_client(use_cookies=False)
    seen = [i for i in client.get('/api/ideas', headers=bearer(alice['key'])).json if i['id'] == left.json['id']]
    assert seen and seen[0]['everyones']
    started = client.post(f"/api/ideas/{left.json['id']}/start", headers=bearer(alice['key']), json={})
    assert started.status_code in (200, 201), started.json
    assert screen.get('/api/ideas').status_code == 403   # it leaves notes, it doesn't read anyone's ideas


def test_a_note_for_someone_is_theirs(house):
    app, _admin, alice, _kitchen = house
    screen = sign_in(app, 'kitchen', PASSWORD)
    people = screen.get('/api/dashboard').json['people']
    assert [p['name'] for p in people] == ['admin', 'alice']
    left = screen.post('/api/dashboard/notes', json={'title': 'Call grandma', 'for': alice['id']}).json
    assert left['created_by'] == alice['id'] and not left['everyones'] and not left['private']
    assert screen.post('/api/dashboard/notes', json={'title': ''}).status_code == 400


def test_the_screen_opens_a_task(house):
    app, _admin, alice, _kitchen = house
    card = make_card(app, alice['key'], title='Hang shelves', description='Two in the hall', due_date='2026-12-20', owner=alice['id'])
    screen = sign_in(app, 'kitchen', PASSWORD)
    task = screen.get(f"/api/dashboard/tasks/{card['id']}").json
    assert task['title'] == 'Hang shelves' and task['description'] == 'Two in the hall'
    assert task['owner'] == 'alice' and task['status'] == 'Not yet' and 'comments' not in task
    app.test_client(use_cookies=False).delete(f"/api/cards/{card['id']}", headers=bearer(alice['key']))
    assert screen.get(f"/api/dashboard/tasks/{card['id']}").status_code == 404   # in the trash


def test_the_screen_shows_shared_notes_only(house):
    app, _admin, alice, _kitchen = house
    client = app.test_client(use_cookies=False)
    for title, private in (('Shared one', False), ('Secret one', True)):
        client.post('/api/ideas', headers=bearer(alice['key']), json={'title': title, 'private': private})
    screen = sign_in(app, 'kitchen', PASSWORD)
    screen.post('/api/dashboard/notes', json={'title': 'From the screen'})
    notes = screen.get('/api/dashboard/notes').json
    assert [n['title'] for n in notes] == ['From the screen', 'Shared one']
    assert notes[0]['everyones'] and not notes[1]['everyones'] and notes[1]['author'] == 'alice'


def test_done_or_removed_on_the_screen_tells_whoever_wrote_it(house):
    app, _admin, alice, _kitchen = house
    from homebase.features import push
    client = app.test_client(use_cookies=False)
    first = client.post('/api/ideas', headers=bearer(alice['key']), json={'title': 'Buy milk', 'private': False}).json
    second = client.post('/api/ideas', headers=bearer(alice['key']), json={'title': 'Fix the gate', 'private': False}).json
    secret = client.post('/api/ideas', headers=bearer(alice['key']), json={'title': 'Secret', 'private': True}).json
    screen = sign_in(app, 'kitchen', PASSWORD)
    own = screen.post('/api/dashboard/notes', json={'title': 'From the screen'}).json
    assert screen.post(f"/api/dashboard/notes/{first['id']}/close", json={'how': 'done'}).status_code == 204
    assert screen.post(f"/api/dashboard/notes/{second['id']}/close", json={'how': 'removed'}).status_code == 204
    assert screen.post(f"/api/dashboard/notes/{own['id']}/close", json={'how': 'done'}).status_code == 204
    assert screen.post(f"/api/dashboard/notes/{secret['id']}/close", json={'how': 'done'}).status_code == 404   # private: not the screen's
    assert screen.post(f"/api/dashboard/notes/{second['id']}/close", json={'how': 'shredded'}).status_code == 400
    assert [n['title'] for n in screen.get('/api/dashboard/notes').json] == []
    bell = client.get('/api/notifications', headers=bearer(alice['key'])).json['items']
    words = sorted(push.describe(item, '2026-12-18') for item in bell if item['kind'] == 'note')
    assert words == ['kitchen marked your note “Buy milk” done', 'kitchen removed your note “Fix the gate”']


def test_the_screens_calendar(house):
    app, _admin, alice, _kitchen = house
    make_card(app, alice['key'], title='Due', due_date='2026-12-22', owner=alice['id'])
    make_card(app, alice['key'], title='Starts only', start_date='2026-12-05')
    make_card(app, alice['key'], title='Done', status='done', due_date='2026-12-01')
    make_card(app, alice['key'], title='Next month', due_date='2027-01-01')
    make_card(app, alice['key'], title='No date')
    screen = sign_in(app, 'kitchen', PASSWORD)
    month = screen.get('/api/dashboard/calendar?month=2026-12').json
    assert [(t['title'], t['date'], t['done']) for t in month['tasks']] == [
        ('Done', '2026-12-01', True), ('Starts only', '2026-12-05', False), ('Due', '2026-12-22', False)]
    assert month['tasks'][2]['owner'] == 'alice'
    assert screen.get('/api/dashboard/calendar?month=2027-01').json['tasks'][0]['title'] == 'Next month'
    assert screen.get('/api/dashboard/calendar?month=nope').status_code == 400


def test_an_admin_sets_the_screens_theme(house):
    app, admin, alice, kitchen = house
    client = app.test_client(use_cookies=False)
    url = f"/api/users/{kitchen['id']}"
    assert client.patch(url, json={'theme': 'frost'}, headers=bearer(alice)).status_code == 403
    assert client.patch(url, json={'theme': 'neon'}, headers=bearer(admin)).status_code == 400
    assert client.patch(f"/api/users/{alice['id']}", json={'theme': 'frost'}, headers=bearer(admin)).status_code == 400
    assert client.patch(url, json={'theme': 'frost'}, headers=bearer(admin)).json['theme'] == 'frost'
    listed = {u['username']: u for u in client.get('/api/users', headers=bearer(admin)).json}
    assert listed['kitchen']['theme'] == 'frost' and 'theme' not in listed['alice']
    screen = sign_in(app, 'kitchen', PASSWORD)
    assert screen.get('/api/dashboard').json['theme'] == 'frost'
    client.patch(url, json={'theme': None}, headers=bearer(admin))
    assert screen.get('/api/dashboard').json['theme'] is None
