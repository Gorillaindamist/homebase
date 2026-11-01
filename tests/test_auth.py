import sqlite3

import pytest

import config
import database
from app import create_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    app = create_app(tmp_path / 'test.db')
    app.config['TESTING'] = True
    result = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
    assert result.exit_code == 0, result.output
    return app


def login(client, username='admin', password='password-12345'):
    token = client.get('/api/auth/csrf').json['csrf_token']
    response = client.post('/api/auth/login', json={'username': username, 'password': password}, headers={'X-CSRF-Token': token})
    assert response.status_code == 200, response.json
    return response.json['csrf_token']


def write(client, method, url, token, data=None):
    return client.open(url, method=method, json=data, headers={'X-CSRF-Token': token})


def test_authentication_and_csrf(app):
    client = app.test_client()
    assert client.get('/').status_code == 302
    assert client.get('/api/cards').status_code == 401
    assert client.post('/api/auth/login', json={}).status_code == 403
    token = login(client)
    assert client.get('/api/cards').status_code == 200
    assert client.post('/api/cards', json={'title': 'X'}).status_code == 403
    assert write(client, 'POST', '/api/auth/logout', token).status_code == 204
    assert client.get('/api/cards').status_code == 401


def test_role_permissions_and_creator(app):
    admin = app.test_client()
    user = app.test_client()
    token = login(admin)
    assert write(admin, 'POST', '/api/users', token, {'username': 'alice', 'password': 'a-secure-password', 'role': 'user'}).status_code == 201
    category = write(admin, 'POST', '/api/categories', token, {'name': 'Work'}).json
    card = write(admin, 'POST', '/api/cards', token, {'title': 'Admin card', 'created_by': 999}).json
    assert card['creator_name'] == 'admin'
    user_token = login(user, 'alice', 'a-secure-password')
    new_card = write(user, 'POST', '/api/cards', user_token, {'title': 'User card', 'created_by': 1}).json
    assert new_card['creator_name'] == 'alice'
    assert write(user, 'PUT', '/api/cards/' + str(card['id']), user_token, {'title': 'Edited', 'category': 'Work'}).status_code == 200
    assert write(user, 'PATCH', '/api/cards/' + str(card['id']), user_token, {'position': 0}).status_code == 200
    for method, url, data in [
        ('DELETE', '/api/cards/' + str(new_card['id']), None),
        ('POST', '/api/categories', {'name': 'Other'}),
        ('PUT', '/api/categories/' + str(category['id']), {'name': 'Other'}),
        ('DELETE', '/api/categories/' + str(category['id']), None),
        ('POST', '/api/users', {'username': 'evil', 'password': 'a-secure-password', 'role': 'admin'}),
    ]:
        assert write(user, method, url, user_token, data).status_code == 403
    assert user.get('/api/users').status_code == 403
    assert write(admin, 'DELETE', '/api/cards/' + str(new_card['id']), token).status_code == 204


def test_last_admin_and_session_revocation(app):
    admin = app.test_client()
    user = app.test_client()
    token = login(admin)
    me = admin.get('/api/auth/me').json['user']
    assert write(admin, 'PATCH', '/api/users/' + str(me['id']), token, {'active': False}).status_code == 400
    assert write(admin, 'PATCH', '/api/users/' + str(me['id']), token, {'role': 'user'}).status_code == 400
    account = write(admin, 'POST', '/api/users', token, {'username': 'alice', 'password': 'a-secure-password', 'role': 'user'}).json
    login(user, 'alice', 'a-secure-password')
    assert write(admin, 'PATCH', '/api/users/' + str(account['id']), token, {'active': False}).status_code == 200
    assert user.get('/api/cards').status_code == 401
    result = app.test_cli_runner().invoke(args=['create-admin', 'other'], input='password-12345\npassword-12345\n')
    assert result.exit_code != 0


def test_password_reset_and_role_change_revoke_sessions(app):
    admin = app.test_client()
    user = app.test_client()
    token = login(admin)
    account = write(admin, 'POST', '/api/users', token, {'username': 'alice', 'password': 'a-secure-password', 'role': 'user'}).json
    login(user, 'alice', 'a-secure-password')
    assert write(admin, 'PATCH', '/api/users/' + str(account['id']), token, {'password': 'different-password'}).status_code == 200
    assert user.get('/api/cards').status_code == 401
    login(user, 'alice', 'different-password')
    assert write(admin, 'PATCH', '/api/users/' + str(account['id']), token, {'role': 'admin'}).status_code == 200
    assert user.get('/api/users').status_code == 401
    login(user, 'alice', 'different-password')
    assert user.get('/api/users').status_code == 200


def test_no_default_secret(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', '')
    with pytest.raises(RuntimeError):
        create_app(tmp_path / 'no-secret.db')


def test_migration_preserves_existing_cards(tmp_path):
    path = tmp_path / 'old.db'
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE cards (id INTEGER PRIMARY KEY, title TEXT, description TEXT, status TEXT, position INTEGER, priority TEXT, due_date TEXT, created_at TEXT, updated_at TEXT)")
    conn.execute("INSERT INTO cards VALUES (1, 'Old', '', 'todo', 0, NULL, NULL, 'now', 'now')")
    conn.commit()
    conn.close()
    database.initialize(path)
    database.initialize(path)
    conn = database.connect(path)
    row = conn.execute('SELECT title, created_by FROM cards').fetchone()
    assert row['title'] == 'Old' and row['created_by'] is None
    conn.close()