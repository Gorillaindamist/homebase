import pytest

import config
import database
from app import create_app
from auth import create_api_key, revoke_api_key


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    app = create_app(tmp_path / 'test.db')
    app.config['TESTING'] = True
    result = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
    assert result.exit_code == 0, result.output
    return app


def make_key(app, username='admin', name='default'):
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        assert user is not None
        token, row = create_api_key(conn, user['id'], name)
    finally:
        conn.close()
    return token, row


def bearer(token):
    return {'Authorization': f'Bearer {token}'}


def test_only_hash_is_stored(app):
    import hashlib

    token, row = make_key(app)
    assert token.startswith('hb_')
    assert row['prefix'] == token[:10]
    assert row['token_hash'] == hashlib.sha256(token.encode('utf-8')).hexdigest()
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        stored = ' '.join(str(value) for row in conn.execute('SELECT * FROM api_keys') for value in row)
    finally:
        conn.close()
    assert token not in stored


def test_bearer_full_card_lifecycle_without_csrf(app):
    token, _ = make_key(app)
    client = app.test_client()
    # No session cookie and no CSRF token anywhere in this conversation.
    assert client.get('/api/workflow', headers=bearer(token)).status_code == 200
    assert client.get('/api/cards', headers=bearer(token)).status_code == 200

    created = client.post('/api/cards', json={'title': 'From API', 'priority': 'high'}, headers=bearer(token))
    assert created.status_code == 201, created.json
    card_id = created.json['id']
    assert created.json['creator_name'] == 'admin'

    updated = client.put(f'/api/cards/{card_id}', json={'title': 'Edited via API', 'status': 'in_progress'}, headers=bearer(token))
    assert updated.status_code == 200, updated.json
    assert updated.json['title'] == 'Edited via API'
    assert updated.json['status'] == 'in_progress'

    moved = client.patch(f'/api/cards/{card_id}', json={'status': 'done', 'position': 0}, headers=bearer(token))
    assert moved.status_code == 200 and moved.json['status'] == 'done'

    # Key belongs to admin, so the admin-only delete is allowed.
    assert client.delete(f'/api/cards/{card_id}', headers=bearer(token)).status_code == 204
    assert client.get(f'/api/cards/{card_id}', headers=bearer(token)).status_code == 404


def test_invalid_and_revoked_keys_rejected(app):
    client = app.test_client()
    assert client.get('/api/cards', headers={'Authorization': 'Bearer hb_not-a-real-key'}).status_code == 401
    assert client.get('/api/cards', headers={'Authorization': 'Bearer '}).status_code == 401
    # A bad key must not fall back to whatever the session cookie says.
    token, _ = make_key(app)
    assert client.get('/api/cards', headers=bearer(token)).status_code == 200

    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        assert revoke_api_key(conn, 'default') is True
        assert revoke_api_key(conn, 'default') is False
    finally:
        conn.close()
    assert client.get('/api/cards', headers=bearer(token)).status_code == 401
    assert client.post('/api/cards', json={'title': 'X'}, headers=bearer(token)).status_code == 401


def test_non_admin_key_keeps_role_limits(app):
    client = app.test_client()
    admin_token, _ = make_key(app, name='admin-key')
    account = client.post('/api/users', json={'username': 'alice', 'password': 'a-secure-password', 'role': 'user'}, headers=bearer(admin_token))
    assert account.status_code == 201, account.json

    conn = database.connect(app.config['DATABASE_PATH'])
    user = conn.execute('SELECT * FROM users WHERE username = ?', ('alice',)).fetchone()
    token, _ = create_api_key(conn, user['id'], 'alice-key')
    conn.close()

    card = client.post('/api/cards', json={'title': 'Admin card'}, headers=bearer(admin_token))
    assert card.status_code == 201
    card_id = card.json['id']

    assert client.get('/api/cards', headers=bearer(token)).status_code == 200
    assert client.put(f'/api/cards/{card_id}', json={'title': 'Touch'}, headers=bearer(token)).status_code == 200
    assert client.delete(f'/api/cards/{card_id}', headers=bearer(token)).status_code == 403
    assert client.post('/api/categories', json={'name': 'Work'}, headers=bearer(token)).status_code == 403
    assert client.get('/api/users', headers=bearer(token)).status_code == 403
    assert client.delete(f'/api/cards/{card_id}', headers=bearer(admin_token)).status_code == 204


def test_last_used_updates_on_write_only(app):
    token, _ = make_key(app)
    client = app.test_client()
    assert client.get('/api/cards', headers=bearer(token)).status_code == 200
    conn = database.connect(app.config['DATABASE_PATH'])
    before = conn.execute("SELECT last_used_at FROM api_keys WHERE name = 'default'").fetchone()['last_used_at']
    conn.close()
    assert before is None

    assert client.post('/api/cards', json={'title': 'X'}, headers=bearer(token)).status_code == 201
    conn = database.connect(app.config['DATABASE_PATH'])
    after = conn.execute("SELECT last_used_at FROM api_keys WHERE name = 'default'").fetchone()['last_used_at']
    conn.close()
    assert after is not None


def test_cli_key_management(app):
    result = app.test_cli_runner().invoke(args=['create-api-key', 'admin', 'ci'])
    assert result.exit_code == 0, result.output
    token = [line for line in result.output.splitlines() if line.startswith('hb_')][0]
    assert app.test_client().get('/api/cards', headers={'Authorization': f'Bearer {token}'}).status_code == 200

    result = app.test_cli_runner().invoke(args=['list-api-keys'])
    assert result.exit_code == 0, result.output
    assert 'ci' in result.output and 'admin' in result.output
    assert token not in result.output

    result = app.test_cli_runner().invoke(args=['revoke-api-key', 'ci'])
    assert result.exit_code == 0, result.output
    assert app.test_client().get('/api/cards', headers={'Authorization': f'Bearer {token}'}).status_code == 401

    result = app.test_cli_runner().invoke(args=['revoke-api-key', 'ci'])
    assert result.exit_code != 0


def test_keys_from_before_the_rename_still_work(app):
    # Keys used to start with kb_. They're looked up by hash, so an existing
    # kb_ key keeps working after new keys switched to hb_.
    import hashlib

    old_token = 'kb_' + 'x' * 43
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        admin_id = conn.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()['id']
        conn.execute(
            'INSERT INTO api_keys (user_id, name, prefix, token_hash, created_at) VALUES (?, ?, ?, ?, ?)',
            (admin_id, 'old-key', old_token[:10], hashlib.sha256(old_token.encode()).hexdigest(),
             '2026-11-01T00:00:00Z'))
        conn.commit()
    finally:
        conn.close()
    client = app.test_client()
    assert client.get('/api/cards', headers=bearer(old_token)).status_code == 200
