import sqlite3

import pytest

from helpers import log_in
from homebase import config, database
from homebase.app import create_app


def write(client, method, url, token, data=None):
    return client.open(url, method=method, json=data, headers={'X-CSRF-Token': token})


def test_authentication_and_csrf(app):
    client = app.test_client()
    assert client.get('/').status_code == 302
    assert client.get('/api/cards').status_code == 401
    assert client.post('/api/auth/login', json={}).status_code == 403
    token = log_in(client)
    assert client.get('/api/cards').status_code == 200
    assert client.post('/api/cards', json={'title': 'X'}).status_code == 403
    assert write(client, 'POST', '/api/auth/logout', token).status_code == 204
    assert client.get('/api/cards').status_code == 401


def test_role_permissions_and_creator(app):
    admin = app.test_client()
    user = app.test_client()
    token = log_in(admin)
    assert write(admin, 'POST', '/api/users', token, {'username': 'alice', 'password': 'a-secure-password', 'role': 'user'}).status_code == 201
    category = write(admin, 'POST', '/api/categories', token, {'name': 'Work'}).json
    card = write(admin, 'POST', '/api/cards', token, {'title': 'Admin card', 'created_by': 999}).json
    assert card['creator_name'] == 'admin'
    user_token = log_in(user, 'alice', 'a-secure-password')
    new_card = write(user, 'POST', '/api/cards', user_token, {'title': 'User card', 'created_by': 1}).json
    assert new_card['creator_name'] == 'alice'
    assert write(user, 'PUT', '/api/cards/' + str(card['id']), user_token, {'title': 'Edited', 'category': 'Work'}).status_code == 200
    assert write(user, 'PATCH', '/api/cards/' + str(card['id']), user_token, {'position': 0}).status_code == 200
    for method, url, data in [
        ('DELETE', '/api/cards/' + str(card['id']), None),      # someone else's card
        ('POST', '/api/categories', {'name': 'Other'}),
        ('PUT', '/api/categories/' + str(category['id']), {'name': 'Other'}),
        ('DELETE', '/api/categories/' + str(category['id']), None),
        ('POST', '/api/users', {'username': 'evil', 'password': 'a-secure-password', 'role': 'admin'}),
    ]:
        assert write(user, method, url, user_token, data).status_code == 403
    assert user.get('/api/users').status_code == 403
    # Users may delete (trash) cards they created; admins any card.
    assert write(user, 'DELETE', '/api/cards/' + str(new_card['id']), user_token).status_code == 204
    assert write(admin, 'DELETE', '/api/cards/' + str(card['id']), token).status_code == 204


def test_last_admin_and_session_revocation(app):
    admin = app.test_client()
    user = app.test_client()
    token = log_in(admin)
    me = admin.get('/api/auth/me').json['user']
    assert write(admin, 'PATCH', '/api/users/' + str(me['id']), token, {'active': False}).status_code == 400
    assert write(admin, 'PATCH', '/api/users/' + str(me['id']), token, {'role': 'user'}).status_code == 400
    account = write(admin, 'POST', '/api/users', token, {'username': 'alice', 'password': 'a-secure-password', 'role': 'user'}).json
    log_in(user, 'alice', 'a-secure-password')
    assert write(admin, 'PATCH', '/api/users/' + str(account['id']), token, {'active': False}).status_code == 200
    assert user.get('/api/cards').status_code == 401
    result = app.test_cli_runner().invoke(args=['create-admin', 'other'], input='password-12345\npassword-12345\n')
    assert result.exit_code != 0


def test_password_reset_and_role_change_revoke_sessions(app):
    admin = app.test_client()
    user = app.test_client()
    token = log_in(admin)
    account = write(admin, 'POST', '/api/users', token, {'username': 'alice', 'password': 'a-secure-password', 'role': 'user'}).json
    log_in(user, 'alice', 'a-secure-password')
    assert write(admin, 'PATCH', '/api/users/' + str(account['id']), token, {'password': 'different-password'}).status_code == 200
    assert user.get('/api/cards').status_code == 401
    log_in(user, 'alice', 'different-password')
    assert write(admin, 'PATCH', '/api/users/' + str(account['id']), token, {'role': 'admin'}).status_code == 200
    assert user.get('/api/users').status_code == 401
    log_in(user, 'alice', 'different-password')
    assert user.get('/api/users').status_code == 200


@pytest.mark.real_password_hashing
def test_passwords_are_stored_with_scrypt(app):
    """The other tests hash cheaply (conftest.py); production must not."""
    admin = app.test_client()
    token = log_in(admin)
    assert write(admin, 'POST', '/api/users', token,
                 {'username': 'alice', 'password': 'a-secure-password', 'role': 'user'}).status_code == 201
    log_in(app.test_client(), 'alice', 'a-secure-password')
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        hashes = [row['password_hash'] for row in conn.execute('SELECT password_hash FROM users ORDER BY id')]
    finally:
        conn.close()
    assert len(hashes) == 2 and all(h.startswith('scrypt:') for h in hashes)


def test_unknown_and_inactive_usernames_cost_a_password_check_too(app, monkeypatch):
    """Otherwise answering faster would tell which usernames exist."""
    import homebase.routes.auth as auth_routes
    checks = []
    real = auth_routes.check_password_hash
    monkeypatch.setattr(auth_routes, 'check_password_hash',
                        lambda stored, password: checks.append(stored) or real(stored, password))
    admin = app.test_client()
    token = log_in(admin)
    created = write(admin, 'POST', '/api/users', token,
                    {'username': 'gone', 'password': 'a-secure-password', 'role': 'user'})
    assert write(admin, 'PATCH', f"/api/users/{created.json['id']}", token, {'active': False}).status_code == 200
    for username in ('nobody-here', 'gone', 'admin'):
        client = app.test_client()
        csrf = client.get('/api/auth/csrf').json['csrf_token']
        checks.clear()
        response = write(client, 'POST', '/api/auth/login', csrf, {'username': username, 'password': 'wrong-password'})
        assert response.status_code == 401 and len(checks) == 1, username


def test_no_default_secret(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', '')
    with pytest.raises(RuntimeError):
        create_app(tmp_path / 'no-secret.db')


def test_update_me_name_and_email(app):
    admin = app.test_client()
    user = app.test_client()
    token = log_in(admin)
    write(admin, 'POST', '/api/users', token, {'username': 'alice', 'password': 'a-secure-password', 'role': 'user'})
    user_token = log_in(user, 'alice', 'a-secure-password')
    updated = write(user, 'PATCH', '/api/auth/me', user_token, {'name': 'Alice A.', 'email': 'alice@example.com'}).json
    assert updated['name'] == 'Alice A.' and updated['email'] == 'alice@example.com'
    assert user.get('/api/auth/me').json['user']['email'] == 'alice@example.com'
    assert write(user, 'PATCH', '/api/auth/me', user_token, {'email': ''}).json['email'] == ''
    assert write(user, 'PATCH', '/api/auth/me', user_token, {'name': ''}).json['name'] == ''
    assert write(user, 'PATCH', '/api/auth/me', user_token, {'username': 'hacker'}).status_code == 400


def test_update_me_rejects_invalid_input(app):
    client = app.test_client()
    token = log_in(client)
    assert write(client, 'PATCH', '/api/auth/me', token, {'email': 'not-an-email'}).status_code == 400
    assert write(client, 'PATCH', '/api/auth/me', token, {}).status_code == 400
    assert write(client, 'PATCH', '/api/auth/me', token, {'name': 'x' * 101}).status_code == 400
    assert write(client, 'PATCH', '/api/auth/me', token, {'password': 'nope'}).status_code == 400


def test_create_and_update_user_with_name_email(app):
    client = app.test_client()
    token = log_in(client)
    created = write(client, 'POST', '/api/users', token,
                    {'username': 'alice', 'password': 'a-secure-password', 'role': 'user',
                     'name': 'Alice', 'email': 'alice@example.com'}).json
    assert created['name'] == 'Alice' and created['email'] == 'alice@example.com'
    updated = write(client, 'PATCH', '/api/users/' + str(created['id']), token,
                    {'name': 'Alice A.', 'email': ''}).json
    assert updated['name'] == 'Alice A.' and updated['email'] == ''
    assert write(client, 'POST', '/api/users', token,
                 {'username': 'bob', 'password': 'a-secure-password', 'role': 'user', 'email': 'bad'}).status_code == 400


def test_cosmetic_edit_does_not_revoke_sessions(app):
    admin = app.test_client()
    user = app.test_client()
    token = log_in(admin)
    account = write(admin, 'POST', '/api/users', token, {'username': 'alice', 'password': 'a-secure-password', 'role': 'user'}).json
    log_in(user, 'alice', 'a-secure-password')
    assert write(admin, 'PATCH', '/api/users/' + str(account['id']), token, {'name': 'Alice', 'email': 'alice@example.com'}).status_code == 200
    assert user.get('/api/cards').status_code == 200


def test_migration_adds_name_and_email_to_users(tmp_path):
    path = tmp_path / 'old.db'
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE, password_hash TEXT, role TEXT, active INTEGER, session_version INTEGER, created_at TEXT)")
    conn.execute("INSERT INTO users VALUES (1, 'legacy', 'hash', 'admin', 1, 1, 'now')")
    conn.commit()
    conn.close()
    database.initialize(path)
    database.initialize(path)
    conn = database.connect(path)
    columns = {row['name'] for row in conn.execute('PRAGMA table_info(users)')}
    assert {'name', 'email'} <= columns
    row = conn.execute('SELECT name, email FROM users WHERE id = 1').fetchone()
    assert row['name'] is None and row['email'] is None
    conn.close()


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


def test_migration_adds_owner_id(tmp_path):
    path = tmp_path / 'old.db'
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE, password_hash TEXT, role TEXT, active INTEGER, session_version INTEGER, created_at TEXT)")
    conn.execute("INSERT INTO users VALUES (1, 'legacy', 'hash', 'admin', 1, 1, 'now')")
    conn.execute("CREATE TABLE cards (id INTEGER PRIMARY KEY, title TEXT, description TEXT, status TEXT, position INTEGER, priority TEXT, category TEXT, start_date TEXT, due_date TEXT, created_by INTEGER, created_at TEXT, updated_at TEXT)")
    conn.execute("INSERT INTO cards (id, title, created_by) VALUES (1, 'Old', 1)")
    conn.commit()
    conn.close()
    database.initialize(path)
    database.initialize(path)
    conn = database.connect(path)
    columns = {row['name'] for row in conn.execute('PRAGMA table_info(cards)')}
    assert 'owner_id' in columns
    row = conn.execute('SELECT owner_id, created_by FROM cards WHERE id = 1').fetchone()
    assert row['owner_id'] is None and row['created_by'] == 1
    conn.close()


def test_card_owner_defaults_to_creator(app):
    admin = app.test_client()
    user = app.test_client()
    token = log_in(admin)
    me = admin.get('/api/auth/me').json['user']
    account = write(admin, 'POST', '/api/users', token, {'username': 'alice', 'password': 'a-secure-password', 'role': 'user'}).json
    # Omitting owner defaults to the creating account.
    card = write(admin, 'POST', '/api/cards', token, {'title': 'Admin card'}).json
    assert card['owner_id'] == me['id'] and card['owner_name'] == 'admin'
    user_token = log_in(user, 'alice', 'a-secure-password')
    alice_card = write(user, 'POST', '/api/cards', user_token, {'title': 'Alice card'}).json
    assert alice_card['owner_id'] == account['id'] and alice_card['owner_name'] == 'alice'
    # An explicit owner at creation time overrides the default.
    explicit = write(admin, 'POST', '/api/cards', token, {'title': 'Assigned', 'owner': account['id']}).json
    assert explicit['owner_id'] == account['id'] and explicit['owner_name'] == 'alice'
    # Any user may reassign ownership.
    updated = write(user, 'PUT', '/api/cards/' + str(card['id']), user_token, {'owner': account['id']}).json
    assert updated['owner_id'] == account['id'] and updated['owner_name'] == 'alice'
    # Setting owner to null clears it.
    cleared = write(admin, 'PUT', '/api/cards/' + str(card['id']), token, {'owner': None}).json
    assert cleared['owner_id'] is None and cleared['owner_name'] is None


def test_card_owner_validation(app):
    client = app.test_client()
    token = log_in(client)
    card = write(client, 'POST', '/api/cards', token, {'title': 'Card'}).json
    assert write(client, 'PUT', '/api/cards/' + str(card['id']), token, {'owner': 9999}).status_code == 400
    assert write(client, 'PUT', '/api/cards/' + str(card['id']), token, {'owner': 'alice'}).status_code == 400
    assert write(client, 'POST', '/api/cards', token, {'title': 'Bad', 'owner': 'nope'}).status_code == 400
    assert write(client, 'POST', '/api/cards', token, {'title': 'Bad', 'owner': 9999}).status_code == 400


def test_users_active_endpoint(app):
    admin = app.test_client()
    user = app.test_client()
    token = log_in(admin)
    write(admin, 'POST', '/api/users', token, {'username': 'alice', 'password': 'a-secure-password', 'role': 'user'})
    user_token = log_in(user, 'alice', 'a-secure-password')
    # Any signed-in user may list active users (unlike the admin-only /users).
    assert user.get('/api/users').status_code == 403
    rows = user.get('/api/users/active').json
    assert {row['username'] for row in rows} == {'admin', 'alice'}
    for row in rows:
        assert set(row.keys()) == {'id', 'username', 'name'}
    # Deactivated users drop out of the picker list.
    account = user.get('/api/auth/me').json['user']
    assert write(admin, 'PATCH', '/api/users/' + str(account['id']), token, {'active': False}).status_code == 200
    rows = admin.get('/api/users/active').json
    assert [row['username'] for row in rows] == ['admin']
    # Unauthenticated requests are rejected.
    assert app.test_client().get('/api/users/active').status_code == 401