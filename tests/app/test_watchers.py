"""Card watchers: who watches, who may remove them, and what they hear about."""
import sqlite3

import pytest

from helpers import admin_session, bearer, key_for
from homebase import database


@pytest.fixture
def people(app):
    """admin plus alice, bob and carol, each with an API key and their user id."""
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    out = {'admin': {'key': admin, 'id': 1}}
    for name in ('alice', 'bob', 'carol'):
        created = client.post('/api/users', headers=bearer(admin),
                              json={'username': name, 'password': 'a-secure-password', 'role': 'user'})
        assert created.status_code == 201
        out[name] = {'key': key_for(app, name), 'id': created.json['id']}
    return client, out


def h(who):
    return bearer(who['key'])


def card_by(client, who, **fields):
    response = client.post('/api/cards', json={'title': 'Fix the gate', **fields}, headers=h(who))
    assert response.status_code == 201, response.json
    return response.json


def watch_items(client, who):
    items = client.get('/api/notifications', headers=h(who)).json['items']
    return [(i['kind'], i['actor'], i['detail']) for i in items if i['kind'] in ('watch', 'watch_added')]


def test_creator_watches_new_cards(app, people):
    client, p = people
    card = card_by(client, p['alice'], owner=p['bob']['id'])
    assert card['watcher_ids'] == [p['alice']['id']]
    listed = client.get(f"/api/cards/{card['id']}/watchers", headers=h(p['bob'])).json
    assert [w['username'] for w in listed] == ['alice']
    board = client.get('/api/cards', headers=h(p['bob'])).json
    assert board[0]['watcher_ids'] == [p['alice']['id']]


def test_watch_yourself_and_add_others(app, people):
    client, p = people
    card = card_by(client, p['alice'])
    url = f"/api/cards/{card['id']}/watchers"
    me = client.post(url, headers=h(p['bob']))
    assert me.status_code == 201
    assert client.post(url, headers=h(p['bob'])).status_code == 200     # already watching
    added = client.post(url, json={'user_id': p['carol']['id']}, headers=h(p['bob']))
    assert added.status_code == 201
    assert [w['username'] for w in added.json] == ['alice', 'bob', 'carol']
    assert watch_items(client, p['carol']) == [('watch_added', 'bob', None)]
    assert watch_items(client, p['bob']) == []    # watching yourself notifies nobody
    assert client.post(url, json={'user_id': 9999}, headers=h(p['bob'])).status_code == 400
    assert client.post(url, json={'user_id': 'x'}, headers=h(p['bob'])).status_code == 400
    assert client.post('/api/cards/9999/watchers', headers=h(p['bob'])).status_code == 404


def test_who_may_remove_a_watcher(app, people):
    client, p = people
    card = card_by(client, p['alice'])
    url = f"/api/cards/{card['id']}/watchers"
    client.post(url, json={'user_id': p['carol']['id']}, headers=h(p['bob']))   # bob added carol
    client.post(url, headers=h(p['bob']))
    # carol can't remove bob; bob (who added carol) can remove carol
    assert client.delete(f"{url}/{p['bob']['id']}", headers=h(p['carol'])).status_code == 403
    assert client.delete(f"{url}/{p['carol']['id']}", headers=h(p['bob'])).status_code == 200
    # the creator can remove anyone; anyone can remove themselves
    client.post(url, json={'user_id': p['carol']['id']}, headers=h(p['bob']))
    assert client.delete(f"{url}/{p['carol']['id']}", headers=h(p['alice'])).status_code == 200
    assert client.delete(f"{url}/{p['bob']['id']}", headers=h(p['bob'])).status_code == 200
    assert client.delete(f"{url}/{p['bob']['id']}", headers=h(p['bob'])).status_code == 404
    assert [w['username'] for w in client.get(url, headers=h(p['bob'])).json] == ['alice']


def test_watchers_hear_about_comments_moves_owners_and_due_dates(app, people):
    client, p = people
    card = card_by(client, p['alice'], owner=p['alice']['id'])
    client.post(f"/api/cards/{card['id']}/watchers", headers=h(p['carol']))
    url = f"/api/cards/{card['id']}"

    client.post(f"{url}/comments", json={'body': 'On it'}, headers=h(p['bob']))
    client.patch(url, json={'status': 'in_progress', 'position': 0}, headers=h(p['bob']))
    client.put(url, json={'owner': p['bob']['id'], 'due_date': '2027-01-10'}, headers=h(p['bob']))
    client.put(url, json={'priority': 'high'}, headers=h(p['bob']))    # not something watchers hear about
    client.put(url, json={'owner': None, 'due_date': None}, headers=h(p['bob']))

    expected = [
        ('watch', 'bob', 'assigned:;due:'),
        ('watch', 'bob', 'assigned:bob;due:2027-01-10'),
        ('watch', 'bob', 'moved:In Progress'),
        ('watch', 'bob', 'commented'),
    ]
    assert watch_items(client, p['carol']) == expected
    # alice owns the card too: she gets the owner's notices once, not watch copies of them
    alice = [(i['kind'], i['detail']) for i in client.get('/api/notifications', headers=h(p['alice'])).json['items']]
    assert ('comment', None) in alice and ('moved', 'In Progress') in alice
    assert ('watch', 'commented') not in alice and ('watch', 'moved:In Progress') not in alice
    assert ('watch', 'assigned:bob;due:2027-01-10') in alice   # no longer the owner: hears as a watcher
    # bob made every change himself, so he hears nothing
    assert watch_items(client, p['bob']) == []


def test_mentioned_watchers_get_one_notice(app, people):
    client, p = people
    card = card_by(client, p['alice'], owner=None)
    client.post(f"/api/cards/{card['id']}/watchers", headers=h(p['carol']))
    client.post(f"/api/cards/{card['id']}/comments", json={'body': '@carol look'}, headers=h(p['bob']))
    kinds = [i['kind'] for i in client.get('/api/notifications', headers=h(p['carol'])).json['items']]
    assert kinds == ['mention']


def test_deactivated_watchers_are_skipped(app, people):
    client, p = people
    card = card_by(client, p['alice'])
    client.post(f"/api/cards/{card['id']}/watchers", headers=h(p['carol']))
    conn = database.connect(app.config['DATABASE_PATH'])
    conn.execute('UPDATE users SET active = 0 WHERE id = ?', (p['carol']['id'],))
    conn.commit()
    conn.close()
    client.post(f"/api/cards/{card['id']}/comments", json={'body': 'hi'}, headers=h(p['bob']))
    conn = database.connect(app.config['DATABASE_PATH'])
    count = conn.execute("SELECT COUNT(*) FROM notifications WHERE user_id = ? AND kind = 'watch'",
                         (p['carol']['id'],)).fetchone()[0]
    conn.close()
    assert count == 0


def test_home_activity_includes_watched_cards(app, people):
    client, p = people
    card = card_by(client, p['alice'], owner=p['alice']['id'])
    client.post(f"/api/cards/{card['id']}/watchers", headers=h(p['carol']))
    client.post(f"/api/cards/{card['id']}/comments", json={'body': 'hi'}, headers=h(p['bob']))
    feed = client.get('/api/home/activity', headers=h(p['carol'])).json
    assert [(e['user'], e['action']) for e in feed] == [('bob', 'comment.create'), ('alice', 'card.create')]
    assert all(e['action'] != 'card.watch' for e in feed)


def test_upgrade_makes_creators_watch_their_live_cards(tmp_path):
    path = tmp_path / 'old.db'
    database.initialize(path)
    conn = database.connect(path)
    conn.execute("INSERT INTO users (id, username, password_hash, role, created_at) VALUES (1, 'a', 'h', 'user', 'now')")
    for card_id, extra in ((1, {}), (2, {'deleted_at': 'x'}), (3, {'archived_at': 'x'}), (4, {'created_by': None})):
        row = {'created_by': 1, 'deleted_at': None, 'archived_at': None, **extra}
        conn.execute("INSERT INTO cards (id, title, status, created_at, updated_at, created_by, deleted_at, archived_at) "
                     "VALUES (?, 't', 'todo', 'now', 'now', ?, ?, ?)",
                     (card_id, row['created_by'], row['deleted_at'], row['archived_at']))
    conn.execute('DROP TABLE card_watchers')
    conn.commit()
    conn.close()
    database.initialize(path)
    database.initialize(path)   # only the first start after the upgrade fills it in
    conn = database.connect(path)
    rows = conn.execute('SELECT card_id, user_id FROM card_watchers').fetchall()
    conn.execute('DELETE FROM card_watchers')
    conn.commit()
    conn.close()
    assert [tuple(r) for r in rows] == [(1, 1)]
    database.initialize(path)
    conn = database.connect(path)
    assert conn.execute('SELECT COUNT(*) FROM card_watchers').fetchone()[0] == 0   # unwatching sticks
    conn.close()
