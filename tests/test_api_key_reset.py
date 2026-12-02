"""Resetting a user's API key from User Mgmt (POST /api/users/<id>/api-key)."""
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


def bearer(token):
    return {'Authorization': f'Bearer {token}'}


def key_for(app, username, name):
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        user = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        return create_api_key(conn, user['id'], name)[0]
    finally:
        conn.close()


@pytest.fixture
def setup(app):
    client = app.test_client()
    admin = key_for(app, 'admin', 'admin-key')
    created = client.post('/api/users', headers=bearer(admin),
                          json={'username': 'local-ai', 'password': 'a-secure-password', 'role': 'user'})
    assert created.status_code == 201
    old_key = key_for(app, 'local-ai', 'local-ai')
    extra_key = key_for(app, 'local-ai', 'stray')
    return client, admin, created.json['id'], old_key, extra_key


def test_reset_replaces_all_keys_with_one_working_key(app, setup):
    client, admin, user_id, old_key, extra_key = setup
    response = client.post(f'/api/users/{user_id}/api-key', headers=bearer(admin))
    assert response.status_code == 201
    body = response.json
    assert body['token'].startswith('hb_') and body['prefix'] == body['token'][:10]
    assert body['name'] == 'local-ai' and body['revoked'] == 2

    for dead in (old_key, extra_key):
        assert client.get('/api/workflow', headers=bearer(dead)).status_code == 401
    new = client.post('/api/cards', json={'title': 'With new key'}, headers=bearer(body['token']))
    assert new.status_code == 201 and new.json['creator_name'] == 'local-ai'

    # The token itself is never stored or logged.
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        stored = ' '.join(str(v) for row in conn.execute('SELECT * FROM api_keys') for v in row)
    finally:
        conn.close()
    assert body['token'] not in stored
    log_text = app.config['ACTIVITY_LOG_PATH'].read_text()
    assert body['token'] not in log_text
    resets = [json.loads(l) for l in log_text.splitlines() if '"apikey.reset"' in l]
    assert resets[-1]['target_user'] == 'local-ai'
    assert resets[-1]['new_prefix'] == body['prefix']
    assert len(resets[-1]['revoked_prefixes']) == 2


def test_user_list_shows_key_status(app, setup):
    client, admin, user_id, _, _ = setup
    users = {u['username']: u for u in client.get('/api/users', headers=bearer(admin)).json}
    assert users['local-ai']['api_key']['count'] == 2
    token = client.post(f'/api/users/{user_id}/api-key', headers=bearer(admin)).json['token']
    users = {u['username']: u for u in client.get('/api/users', headers=bearer(admin)).json}
    assert users['local-ai']['api_key']['prefix'] == token[:10]
    assert users['local-ai']['api_key']['count'] == 1
    assert 'token_hash' not in json.dumps(users)


def test_create_key_for_user_without_one(app, setup):
    client, admin, _, _, _ = setup
    created = client.post('/api/users', headers=bearer(admin),
                          json={'username': 'bob', 'password': 'a-secure-password', 'role': 'user'}).json
    users = {u['username']: u for u in client.get('/api/users', headers=bearer(admin)).json}
    assert users['bob']['api_key'] is None
    response = client.post(f"/api/users/{created['id']}/api-key", headers=bearer(admin))
    assert response.status_code == 201 and response.json['revoked'] == 0


def test_reset_is_admin_only_and_checks_user(app, setup):
    client, admin, user_id, old_key, _ = setup
    assert client.post(f'/api/users/{user_id}/api-key', headers=bearer(old_key)).status_code == 403
    assert client.get('/api/workflow', headers=bearer(old_key)).status_code == 200  # untouched
    assert client.post('/api/users/9999/api-key', headers=bearer(admin)).status_code == 404


def test_browser_reset_requires_csrf(app, setup):
    client, _, user_id, _, _ = setup
    browser = app.test_client()
    token = browser.get('/api/auth/csrf').json['csrf_token']
    login = browser.post('/api/auth/login', json={'username': 'admin', 'password': 'password-12345'},
                         headers={'X-CSRF-Token': token})
    csrf = login.json['csrf_token']
    assert browser.post(f'/api/users/{user_id}/api-key').status_code in (400, 403)
    ok = browser.post(f'/api/users/{user_id}/api-key', headers={'X-CSRF-Token': csrf})
    assert ok.status_code == 201
