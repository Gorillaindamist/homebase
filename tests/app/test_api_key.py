import re
import time
from datetime import datetime, timedelta, timezone

import pytest

from helpers import admin_session, bearer, key_for
from homebase import database
from homebase.features import auth
from homebase.features.api_keys import create_api_key, revoke_api_key


def make_key(app, username='admin', name='default'):
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        assert user is not None
        token, row = create_api_key(conn, user['id'], name)
    finally:
        conn.close()
    return token, row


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

    # The key's account created this card, so it may delete it.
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
        assert revoke_api_key(conn, token[:10]) == 1
        assert revoke_api_key(conn, token[:10]) == 0
    finally:
        conn.close()
    assert client.get('/api/cards', headers=bearer(token)).status_code == 401
    assert client.post('/api/cards', json={'title': 'X'}, headers=bearer(token)).status_code == 401


def test_non_admin_key_keeps_role_limits(app):
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    account = client.post('/api/users', json={'username': 'alice', 'password': 'a-secure-password', 'role': 'user'}, headers=admin)
    assert account.status_code == 201, account.json

    token = key_for(app, 'alice', 'alice-key')

    card = client.post('/api/cards', json={'title': 'Admin card'}, headers=admin)
    assert card.status_code == 201
    card_id = card.json['id']

    assert client.get('/api/cards', headers=bearer(token)).status_code == 200
    assert client.put(f'/api/cards/{card_id}', json={'title': 'Touch'}, headers=bearer(token)).status_code == 200
    assert client.delete(f'/api/cards/{card_id}', headers=bearer(token)).status_code == 403
    assert client.post('/api/categories', json={'name': 'Work'}, headers=bearer(token)).status_code == 403
    assert client.get('/api/users', headers=bearer(token)).status_code == 403
    assert client.delete(f'/api/cards/{card_id}', headers=admin).status_code == 204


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


@pytest.mark.parametrize('minutes_ago, updated', [(4, False), (6, True)])
def test_last_used_written_at_most_every_five_minutes(app, minutes_ago, updated):
    token, _ = make_key(app)
    earlier = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime('%Y-%m-%dT%H:%M:%SZ')
    conn = database.connect(app.config['DATABASE_PATH'])
    conn.execute('UPDATE api_keys SET last_used_at = ?', (earlier,))
    conn.commit()

    assert app.test_client().post('/api/cards', json={'title': 'X'}, headers=bearer(token)).status_code == 201

    after = conn.execute('SELECT last_used_at FROM api_keys').fetchone()['last_used_at']
    conn.close()
    assert (after != earlier) is updated


def test_busy_database_skips_last_used_and_the_request_goes_on(app, monkeypatch):
    token, _ = make_key(app)
    client = app.test_client()
    other = database.connect(app.config['DATABASE_PATH'])
    other.execute('BEGIN IMMEDIATE')

    # Editing a missing card writes nothing, so another writer can't delay it.
    started = time.monotonic()
    response = client.put('/api/cards/9999', json={'title': 'X'}, headers=bearer(token))
    assert response.status_code == 404
    assert time.monotonic() - started < database.BUSY_TIMEOUT_MS / 1000 / 2

    # The other writer finishes after the timestamp was skipped: the same
    # request's own write must still work, with its normal busy timeout.
    record = auth._record_key_use
    seen = []

    def record_then_release(conn, *args):
        record(conn, *args)
        seen.append((conn.in_transaction, conn.execute('PRAGMA busy_timeout').fetchone()[0]))
        other.rollback()

    monkeypatch.setattr(auth, '_record_key_use', record_then_release)
    assert client.post('/api/cards', json={'title': 'X'}, headers=bearer(token)).status_code == 201
    assert seen == [(False, database.BUSY_TIMEOUT_MS)]
    assert other.execute('SELECT last_used_at FROM api_keys').fetchone()['last_used_at'] is None

    # The next write, with the database free, records it.
    assert client.post('/api/cards', json={'title': 'Y'}, headers=bearer(token)).status_code == 201
    assert other.execute('SELECT last_used_at FROM api_keys').fetchone()['last_used_at'] is not None
    other.close()


def test_cli_key_management(app):
    result = app.test_cli_runner().invoke(args=['create-api-key', 'admin', 'ci'])
    assert result.exit_code == 0, result.output
    token = [line for line in result.output.splitlines() if line.startswith('hb_')][0]
    assert app.test_client().get('/api/cards', headers={'Authorization': f'Bearer {token}'}).status_code == 200

    result = app.test_cli_runner().invoke(args=['list-api-keys'])
    assert result.exit_code == 0, result.output
    assert 'ci' in result.output and 'admin' in result.output
    assert token not in result.output

    # Pasted as list-api-keys shows it, with the trailing ellipsis.
    result = app.test_cli_runner().invoke(args=['revoke-api-key', token[:10] + '…'])
    assert result.exit_code == 0, result.output
    assert app.test_client().get('/api/cards', headers={'Authorization': f'Bearer {token}'}).status_code == 401

    result = app.test_cli_runner().invoke(args=['revoke-api-key', token[:10]])
    assert result.exit_code != 0


def test_cli_revoke_takes_one_key_even_when_names_repeat(app):
    """Key names can repeat (the CLI's default is "default"); revoking one must leave the other."""
    tokens = []
    for _ in range(2):
        result = app.test_cli_runner().invoke(args=['create-api-key', 'admin'])
        tokens.append([line for line in result.output.splitlines() if line.startswith('hb_')][0])
    result = app.test_cli_runner().invoke(args=['revoke-api-key', tokens[0][:10]])
    assert result.exit_code == 0, result.output
    assert app.test_client().get('/api/cards', headers={'Authorization': f'Bearer {tokens[0]}'}).status_code == 401
    assert app.test_client().get('/api/cards', headers={'Authorization': f'Bearer {tokens[1]}'}).status_code == 200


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


# ---- keys never carry administrator rights ----------------------------------

@pytest.fixture
def promoted(app):
    """claude, made an administrator after its key was created."""
    client, admin = app.test_client(use_cookies=False), admin_session(app)
    account = client.post('/api/users', headers=admin, json={
        'username': 'claude', 'password': 'a-secure-password', 'role': 'user'}).json
    key = bearer(make_key(app, 'claude', 'claude')[0])
    assert client.patch(f"/api/users/{account['id']}", headers=admin, json={'role': 'admin'}).status_code == 200
    return client, admin, key, account['id']


def test_promoting_an_account_gives_its_key_no_admin_endpoint(app, promoted):
    client, _, key, _ = promoted
    checked = set()
    for rule in app.url_map.iter_rules():
        if not getattr(app.view_functions[rule.endpoint], 'admin_only', False):
            continue
        url = rule.rule
        for argument in rule.arguments:
            url = re.sub(r'<(\w+:)?' + argument + '>', '1', url)
        for method in rule.methods - {'HEAD', 'OPTIONS'}:
            response = client.open(url, method=method, headers=key, json={})
            assert response.status_code == 403, (method, url)
            assert 'API keys' in response.json['error'], (method, url)
            checked.add((method, rule.rule))
    # The walk really found them, including the most sensitive ones.
    assert {('GET', '/api/users'), ('POST', '/api/users'), ('PATCH', '/api/users/<int:user_id>'),
            ('POST', '/api/users/<int:user_id>/api-keys'), ('PATCH', '/api/api-keys/<int:key_id>'), ('DELETE', '/api/trash'),
            ('POST', '/api/archive/purge'), ('POST', '/api/status/update'),
            ('PUT', '/api/status/certificate'),
            ('POST', '/api/status/restart')} <= checked


def test_a_promoted_key_cannot_grant_itself_a_sign_in(app, promoted):
    client, admin, key, user_id = promoted
    assert client.post('/api/users', headers=key, json={
        'username': 'backdoor', 'password': 'a-secure-password', 'role': 'admin'}).status_code == 403
    for target in (1, user_id):
        assert client.patch(f'/api/users/{target}', headers=key,
                            json={'password': 'changed-password-1'}).status_code == 403
        assert client.post(f'/api/users/{target}/api-keys', headers=key).status_code == 403
    assert client.patch('/api/auth/me', headers=key, json={'role': 'admin'}).status_code == 400
    assert {u['username'] for u in client.get('/api/users', headers=admin).json} == {'admin', 'claude'}
    admin_session(app)   # the administrator's password is unchanged


def test_a_promoted_key_deletes_only_its_own_cards_and_comments(app, promoted):
    client, admin, key, _ = promoted
    cards, comments = [], []
    for who in (admin, key):
        cards.append(client.post('/api/cards', json={'title': 'Card'}, headers=who).json['id'])
        comments.append(client.post(f'/api/cards/{cards[0]}/comments', json={'body': 'Hi'}, headers=who).json['id'])
    assert [client.delete(f'/api/comments/{i}', headers=key).status_code for i in comments] == [403, 204]
    assert [client.delete(f'/api/cards/{i}', headers=key).status_code for i in cards] == [403, 204]


def test_the_account_is_an_admin_only_when_signed_in(app, promoted):
    client, _, key, _ = promoted
    assert client.get('/api/auth/me', headers=key).json['user']['role'] == 'user'
    signed_in = admin_session(app, 'claude', 'a-secure-password')
    assert client.get('/api/auth/me', headers=signed_in).json['user']['role'] == 'admin'
    assert client.get('/api/users', headers=signed_in).status_code == 200
