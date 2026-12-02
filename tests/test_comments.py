"""Card comments, @mentions, and bell notifications."""
import json

import pytest

from helpers import admin_session, bearer
from homebase import config, database
from homebase.app import create_app
from homebase.features import comments as comment_repo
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
    """admin plus two regular users, each with an API key and their user id."""
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    out = {'admin': {'key': admin, 'id': 1}}
    for name in ('alice', 'bob'):
        created = client.post('/api/users', headers=bearer(admin),
                              json={'username': name, 'password': 'a-secure-password', 'role': 'user'})
        assert created.status_code == 201
        out[name] = {'key': key_for(app, name), 'id': created.json['id']}
    return client, out


def card_by(client, who, **fields):
    response = client.post('/api/cards', json={'title': 'Fix the gate', **fields}, headers=bearer(who['key']))
    assert response.status_code == 201, response.json
    return response.json


def comment(client, who, card_id, body):
    return client.post(f'/api/cards/{card_id}/comments', json={'body': body}, headers=bearer(who['key']))


def bell(client, who):
    return client.get('/api/notifications', headers=bearer(who['key'])).json


def test_add_and_list_comments(app, people):
    client, p = people
    card = card_by(client, p['alice'])
    first = comment(client, p['alice'], card['id'], '  First!  ')
    assert first.status_code == 201
    assert first.json['body'] == 'First!' and first.json['username'] == 'alice'
    comment(client, p['bob'], card['id'], 'Second')
    listed = client.get(f"/api/cards/{card['id']}/comments", headers=bearer(p['bob']['key'])).json
    assert [(c['username'], c['body']) for c in listed] == [('alice', 'First!'), ('bob', 'Second')]
    assert client.get(f"/api/cards/{card['id']}", headers=bearer(p['bob']['key'])).json['comment_count'] == 2


def test_comment_validation(app, people):
    client, p = people
    card = card_by(client, p['alice'])
    assert comment(client, p['alice'], card['id'], '   ').status_code == 400
    assert comment(client, p['alice'], card['id'], 'x' * 2001).status_code == 400
    assert comment(client, p['alice'], 999, 'hi').status_code == 404
    assert client.get('/api/cards/999/comments', headers=bearer(p['alice']['key'])).status_code == 404


def test_mention_notifies_the_mentioned_user_only(app, people):
    client, p = people
    card = card_by(client, p['admin'], owner=None)
    comment(client, p['alice'], card['id'], 'Can @bob take this? cc @alice and @nobody')
    bob = bell(client, p['bob'])
    assert bob['unread'] == 1
    item = bob['items'][0]
    assert (item['kind'], item['actor'], item['card_title']) == ('mention', 'alice', 'Fix the gate')
    assert 'take this' in item['excerpt']
    assert bell(client, p['alice'])['unread'] == 0     # mentioning yourself does nothing
    assert bell(client, p['admin'])['unread'] == 0     # not mentioned, doesn't own the card


def test_mention_parsing_rules(app, people):
    client, p = people
    card = card_by(client, p['admin'], owner=None)
    with app.app_context():
        conn = database.connect(app.config['DATABASE_PATH'])
        try:
            names = lambda body: [u['username'] for u in comment_repo.mentioned_users(conn, body)]
            assert names('thanks @bob.') == ['bob']               # trailing period
            assert names('@BOB and @bob again') == ['bob']        # case-insensitive, once
            assert names('mail bob@alice.com') == []              # email address isn't a mention
            assert names('@al') == []                             # too short to be a username
            assert names('@alice, @bob') == ['alice', 'bob']
        finally:
            conn.close()
    # Deactivated users aren't notified.
    client.patch(f"/api/users/{p['bob']['id']}", json={'active': False}, headers=bearer(p['admin']['key']))
    comment(client, p['alice'], card['id'], 'hey @bob')
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        assert conn.execute('SELECT COUNT(*) FROM notifications WHERE user_id = ?', (p['bob']['id'],)).fetchone()[0] == 0
    finally:
        conn.close()


def test_owner_is_notified_of_comments_once(app, people):
    client, p = people
    card = card_by(client, p['bob'])                           # owned by bob
    comment(client, p['alice'], card['id'], 'Looks good')
    comment(client, p['alice'], card['id'], 'Also @bob please check')   # mention, not a second "comment"
    comment(client, p['bob'], card['id'], 'Thanks')            # own comment: nothing
    kinds = [i['kind'] for i in bell(client, p['bob'])['items']]
    assert kinds == ['mention', 'comment']


def test_assignment_and_move_notifications(app, people):
    client, p = people
    card = card_by(client, p['admin'], owner=p['alice']['id'])          # assigned at creation
    client.patch(f"/api/cards/{card['id']}", json={'status': 'in_progress', 'position': 0},
                 headers=bearer(p['bob']['key']))                         # bob moves alice's card
    client.put(f"/api/cards/{card['id']}", json={'status': 'done'}, headers=bearer(p['alice']['key']))  # own move
    client.put(f"/api/cards/{card['id']}", json={'owner': p['bob']['id']}, headers=bearer(p['admin']['key']))
    alice = bell(client, p['alice'])['items']
    assert [(i['kind'], i['actor'], i['detail']) for i in alice] == [
        ('moved', 'bob', 'In Progress'), ('assigned', 'admin', None)]
    assert [i['kind'] for i in bell(client, p['bob'])['items']] == ['assigned']
    card_by(client, p['alice'])                                         # self-owned: no notification
    assert len(bell(client, p['alice'])['items']) == 2


def test_notifications_are_private_and_mark_read(app, people):
    client, p = people
    card = card_by(client, p['admin'], owner=None)
    for i in range(3):
        comment(client, p['alice'], card['id'], f'@bob ping {i}')
    items = bell(client, p['bob'])['items']
    assert bell(client, p['admin'])['items'] == []
    # Marking someone else's ids does nothing.
    other = client.post('/api/notifications/read', json={'ids': [i['id'] for i in items]},
                        headers=bearer(p['alice']['key']))
    assert other.json['marked'] == 0 and bell(client, p['bob'])['unread'] == 3
    one = client.post('/api/notifications/read', json={'ids': [items[0]['id']]}, headers=bearer(p['bob']['key']))
    assert one.json['marked'] == 1 and bell(client, p['bob'])['unread'] == 2
    rest = client.post('/api/notifications/read', json={}, headers=bearer(p['bob']['key']))
    assert rest.json['marked'] == 2 and bell(client, p['bob'])['unread'] == 0
    assert client.post('/api/notifications/read', json={'ids': 'all'},
                       headers=bearer(p['bob']['key'])).status_code == 400
    assert len(client.get('/api/notifications?limit=1', headers=bearer(p['bob']['key'])).json['items']) == 1


def test_delete_comment_permissions_and_cascade(app, people):
    client, p = people
    card = card_by(client, p['admin'], owner=None)
    mine = comment(client, p['alice'], card['id'], '@bob draft').json
    assert client.delete(f"/api/comments/{mine['id']}", headers=bearer(p['bob']['key'])).status_code == 403
    assert client.delete(f"/api/comments/{mine['id']}", headers=bearer(p['alice']['key'])).status_code == 204
    assert bell(client, p['bob'])['items'] == []          # its notification went with it
    other = comment(client, p['bob'], card['id'], 'keep?').json
    assert client.delete(f"/api/comments/{other['id']}", headers=bearer(p['admin']['key'])).status_code == 204
    assert client.delete('/api/comments/999', headers=bearer(p['admin']['key'])).status_code == 404

    # Trashing a card keeps its comments but hides its notifications;
    # restoring brings them back; deleting it for good removes both.
    comment(client, p['alice'], card['id'], 'hi @bob')
    assert client.delete(f"/api/cards/{card['id']}", headers=bearer(p['admin']['key'])).status_code == 204
    assert bell(client, p['bob']) == {'unread': 0, 'items': []}
    assert comment(client, p['alice'], card['id'], 'too late').status_code == 404
    client.post(f"/api/trash/{card['id']}/restore", headers=bearer(p['admin']['key']))
    assert bell(client, p['bob'])['unread'] == 1
    assert len(client.get(f"/api/cards/{card['id']}/comments", headers=bearer(p['bob']['key'])).json) == 1
    client.delete(f"/api/cards/{card['id']}", headers=bearer(p['admin']['key']))
    assert client.delete(f"/api/trash/{card['id']}", headers=bearer(p['admin']['key'])).status_code == 204
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        assert conn.execute('SELECT COUNT(*) FROM card_comments').fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM notifications').fetchone()[0] == 0
    finally:
        conn.close()


def test_comments_are_in_the_activity_log(app, people):
    client, p = people
    card = card_by(client, p['admin'], owner=None)
    c = comment(client, p['alice'], card['id'], 'note for @bob').json
    client.delete(f"/api/comments/{c['id']}", headers=bearer(p['alice']['key']))
    log = [json.loads(l) for l in app.config['ACTIVITY_LOG_PATH'].read_text().splitlines()]
    created = [e for e in log if e['action'] == 'comment.create'][0]
    deleted = [e for e in log if e['action'] == 'comment.delete'][0]
    assert (created['user'], created['mentions']) == ('alice', ['bob'])
    assert deleted['body'] == 'note for @bob'       # kept for recovery
    # comment_count never shows up as a card change.
    assert all('comment_count' not in (e.get('changes') or {}) for e in log)


def test_notifications_are_pruned_per_user(app, people, monkeypatch):
    client, p = people
    monkeypatch.setattr(comment_repo, 'NOTIFICATIONS_KEPT', 5)
    card = card_by(client, p['admin'], owner=None)
    for i in range(8):
        comment(client, p['alice'], card['id'], f'@bob {i}')
    items = client.get('/api/notifications?limit=100', headers=bearer(p['bob']['key'])).json['items']
    assert len(items) == 5
    assert items[0]['excerpt'] == '@bob 7'
