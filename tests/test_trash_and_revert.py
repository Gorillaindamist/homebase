"""Trash (soft delete), creator-only delete, and reverting logged edits."""
import json

import pytest

import config
import database
from app import create_app
from auth import create_api_key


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
    client = app.test_client()
    admin = key_for(app, 'admin')
    out = {'admin': {'Authorization': f'Bearer {admin}'}}
    for name in ('spencer', 'claude'):
        created = client.post('/api/users', headers=out['admin'],
                              json={'username': name, 'password': 'a-secure-password', 'role': 'user'})
        out[name] = {'Authorization': f'Bearer {key_for(app, name)}'}
        out[name + '_id'] = created.json['id']
    return client, out


def new_card(client, who, **fields):
    return client.post('/api/cards', json={'title': 'Card', **fields}, headers=who).json


def log(app):
    return [json.loads(line) for line in app.config['ACTIVITY_LOG_PATH'].read_text().splitlines()]


# ---- creator-only delete ---------------------------------------------------

def test_users_delete_only_cards_they_created(app, people):
    client, p = people
    mine = new_card(client, p['claude'], title='Claude made this')
    theirs = new_card(client, p['spencer'], title='Spencer made this')
    assert client.delete(f"/api/cards/{theirs['id']}", headers=p['claude']).status_code == 403
    assert client.get(f"/api/cards/{theirs['id']}", headers=p['spencer']).status_code == 200
    assert client.delete(f"/api/cards/{mine['id']}", headers=p['claude']).status_code == 204
    # Owning a card isn't enough: spencer owns claude's next card but didn't create it.
    assigned = new_card(client, p['claude'], owner=p['spencer_id'])
    assert client.delete(f"/api/cards/{assigned['id']}", headers=p['spencer']).status_code == 403
    # Admins can delete any card.
    assert client.delete(f"/api/cards/{theirs['id']}", headers=p['admin']).status_code == 204
    assert client.delete('/api/cards/999', headers=p['claude']).status_code == 404


# ---- trash -------------------------------------------------------------------

def test_deleted_cards_go_to_the_trash_and_vanish_everywhere(app, people):
    client, p = people
    epic = client.post('/api/epics', json={'title': 'E'}, headers=p['spencer']).json
    client.post('/api/categories', json={'name': 'Work'}, headers=p['admin'])
    keep = new_card(client, p['claude'], title='Keep', epic=epic['id'], category='Work')
    gone = new_card(client, p['claude'], title='Gone', epic=epic['id'], category='Work')
    client.post(f"/api/cards/{gone['id']}/comments", json={'body': 'a note'}, headers=p['spencer'])
    client.delete(f"/api/cards/{gone['id']}", headers=p['claude'])

    assert [c['title'] for c in client.get('/api/cards', headers=p['spencer']).json] == ['Keep']
    assert client.get(f"/api/cards/{gone['id']}", headers=p['spencer']).status_code == 404
    assert client.put(f"/api/cards/{gone['id']}", json={'title': 'x'}, headers=p['admin']).status_code == 404
    assert client.get(f"/api/epics/{epic['id']}", headers=p['spencer']).json['card_count'] == 1
    assert client.get('/api/categories', headers=p['spencer']).json[0]['card_count'] == 1
    assert client.get(f"/api/cards/{keep['id']}", headers=p['spencer']).json['position'] == 0

    trash = client.get('/api/trash', headers=p['admin']).json
    assert [(c['title'], c['deleted_by_name'], c['comment_count']) for c in trash] == [('Gone', 'claude', 1)]
    assert client.get('/api/trash', headers=p['claude']).status_code == 403


def test_restore_puts_the_card_back_with_its_comments(app, people):
    client, p = people
    epic = client.post('/api/epics', json={'title': 'E'}, headers=p['spencer']).json
    card = new_card(client, p['claude'], title='Oops', epic=epic['id'])
    new_card(client, p['claude'], title='Other')
    client.post(f"/api/cards/{card['id']}/comments", json={'body': 'keep me'}, headers=p['spencer'])
    client.delete(f"/api/cards/{card['id']}", headers=p['claude'])

    assert client.post(f"/api/trash/{card['id']}/restore", headers=p['claude']).status_code == 403
    restored = client.post(f"/api/trash/{card['id']}/restore", headers=p['admin'])
    assert restored.status_code == 200
    assert (restored.json['title'], restored.json['epic_id'], restored.json['position']) == ('Oops', epic['id'], 1)
    assert [c['body'] for c in client.get(f"/api/cards/{card['id']}/comments", headers=p['spencer']).json] == ['keep me']
    assert client.get('/api/trash', headers=p['admin']).json == []
    assert client.post(f"/api/trash/{card['id']}/restore", headers=p['admin']).status_code == 404


def test_purge_and_empty_trash_log_everything_first(app, people):
    client, p = people
    a = new_card(client, p['claude'], title='A')
    b = new_card(client, p['claude'], title='B')
    live = new_card(client, p['claude'], title='Live')
    client.post(f"/api/cards/{a['id']}/comments", json={'body': 'last words'}, headers=p['spencer'])
    for card in (a, b):
        client.delete(f"/api/cards/{card['id']}", headers=p['claude'])

    assert client.delete(f"/api/trash/{a['id']}", headers=p['claude']).status_code == 403
    assert client.delete(f"/api/trash/{live['id']}", headers=p['admin']).status_code == 404   # not in trash
    assert client.delete(f"/api/trash/{a['id']}", headers=p['admin']).status_code == 204
    assert client.delete('/api/trash', headers=p['admin']).json == {'purged': 1}
    assert client.get('/api/trash', headers=p['admin']).json == []
    assert [c['title'] for c in client.get('/api/cards', headers=p['admin']).json] == ['Live']

    purged = [e for e in log(app) if e['action'] == 'card.purge']
    assert [e['title'] for e in purged] == ['A', 'B']
    assert purged[0]['card']['title'] == 'A'
    assert [c['body'] for c in purged[0]['comments']] == ['last words']


# ---- revert ------------------------------------------------------------------

def last_change(app, action='card.update'):
    return [e for e in log(app) if e['action'] == action][-1]


def test_revert_undoes_an_ai_rewrite(app, people):
    client, p = people
    card = new_card(client, p['spencer'], title='Build new home lab server hardware',
                    description='- step 1\n- step 2', priority='high')
    client.put(f"/api/cards/{card['id']}", json={'title': 'Tear down', 'description': 'rewritten'},
               headers=p['claude'])
    entry = last_change(app)
    assert entry['user'] == 'claude'

    assert client.post(f"/api/cards/{card['id']}/revert", json={'changes': entry['changes']},
                       headers=p['claude']).status_code == 403
    response = client.post(f"/api/cards/{card['id']}/revert", json={'changes': entry['changes']},
                           headers=p['admin'])
    assert response.status_code == 200
    assert sorted(response.json['reverted']) == ['description', 'title']
    back = response.json['card']
    assert (back['title'], back['description'], back['priority']) == \
        ('Build new home lab server hardware', '- step 1\n- step 2', 'high')
    reverted = last_change(app, 'card.revert')
    assert reverted['user'] == 'admin' and reverted['changes']['title'] == ['Tear down', 'Build new home lab server hardware']


def test_revert_skips_fields_changed_again(app, people):
    client, p = people
    card = new_card(client, p['spencer'], title='Original', priority='low')
    client.put(f"/api/cards/{card['id']}", json={'title': 'AI title', 'priority': 'high'}, headers=p['claude'])
    entry = last_change(app)
    client.put(f"/api/cards/{card['id']}", json={'title': 'Spencer fixed it'}, headers=p['spencer'])

    response = client.post(f"/api/cards/{card['id']}/revert", json={'changes': entry['changes']}, headers=p['admin'])
    assert response.json['reverted'] == ['priority'] and response.json['skipped'] == ['title']
    assert response.json['card']['title'] == 'Spencer fixed it'     # later edit untouched
    assert response.json['card']['priority'] == 'low'

    again = client.post(f"/api/cards/{card['id']}/revert", json={'changes': entry['changes']}, headers=p['admin'])
    assert again.status_code == 409


def test_revert_moves_status_owner_and_epic_back(app, people):
    client, p = people
    epic = client.post('/api/epics', json={'title': 'E'}, headers=p['spencer']).json
    card = new_card(client, p['spencer'], owner=p['spencer_id'], epic=epic['id'])
    client.put(f"/api/cards/{card['id']}", json={'status': 'done', 'owner': p['claude_id'], 'epic': None},
               headers=p['claude'])
    entry = last_change(app)
    back = client.post(f"/api/cards/{card['id']}/revert", json={'changes': entry['changes']}, headers=p['admin']).json['card']
    assert (back['status'], back['owner_id'], back['epic_id']) == ('todo', p['spencer_id'], epic['id'])


def test_revert_validation(app, people):
    client, p = people
    card = new_card(client, p['spencer'])
    url = f"/api/cards/{card['id']}/revert"
    assert client.post(url, json={}, headers=p['admin']).status_code == 400
    assert client.post(url, json={'changes': {'title': 'x'}}, headers=p['admin']).status_code == 400
    # Only derived fields: nothing to apply.
    assert client.post(url, json={'changes': {'owner_name': ['a', 'b']}}, headers=p['admin']).status_code == 409
    client.delete(f"/api/cards/{card['id']}", headers=p['admin'])
    assert client.post(url, json={'changes': {'title': ['a', 'Card']}}, headers=p['admin']).status_code == 404
