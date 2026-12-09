"""Login throttling, SQLite connection settings, and atomic card writes."""
import re
import sqlite3
import threading

import pytest

from helpers import add_user, admin_session, log_in
from homebase import database
from homebase.features import cards as card_repo


def client_from(app, ip='10.0.0.1'):
    client = app.test_client()
    client.environ_base['REMOTE_ADDR'] = ip
    return client


def attempt(client, username='admin', password='password-12345'):
    token = client.get('/api/auth/csrf').json['csrf_token']
    return client.post('/api/auth/login', json={'username': username, 'password': password},
                       headers={'X-CSRF-Token': token})


def write(client, method, url, token, data=None):
    return client.open(url, method=method, json=data, headers={'X-CSRF-Token': token})


def connect(app):
    return database.connect(app.config['DATABASE_PATH'])


# --- 1. Login throttling ------------------------------------------------------

def test_account_is_throttled_after_five_failures_from_one_ip(app):
    client = client_from(app)
    for _ in range(5):
        assert attempt(client, password='wrong-password').status_code == 401
    # Even the correct password is refused once throttled.
    blocked = attempt(client)
    assert blocked.status_code == 429
    assert 'Too many failed sign-in attempts' in blocked.json['error']
    assert 0 < int(blocked.headers['Retry-After']) <= 15 * 60 + 1
    # The real owner on another machine is not locked out.
    assert attempt(client_from(app, '10.0.0.2')).status_code == 200


def test_username_match_is_case_insensitive(app):
    client = client_from(app)
    for name in ('admin', 'ADMIN', 'Admin', 'aDmin', 'admiN'):
        assert attempt(client, username=name, password='wrong-password').status_code == 401
    assert attempt(client).status_code == 429


def test_ip_is_throttled_after_twenty_failures_across_usernames(app):
    client = client_from(app)
    for index in range(20):
        assert attempt(client, username=f'user{index}', password='wrong-password').status_code == 401
    assert attempt(client).status_code == 429
    assert attempt(client_from(app, '10.0.0.2')).status_code == 200


def test_successful_login_clears_failures(app):
    client = client_from(app)
    for _ in range(4):
        assert attempt(client, password='wrong-password').status_code == 401
    log_in(client)
    for _ in range(4):
        assert attempt(client, password='wrong-password').status_code == 401
    assert attempt(client).status_code == 200


def test_a_known_device_is_not_locked_out_by_others_at_the_same_address(app):
    """Behind rootless Docker everyone shares one address; a browser that signed
    in before keeps its own count, for the per-account and the per-address limit."""
    mine = client_from(app)
    log_in(mine)
    stranger = client_from(app)
    for _ in range(5):
        attempt(stranger, password='wrong-password')
    for index in range(15):
        attempt(stranger, username=f'user{index}', password='wrong-password')
    assert attempt(stranger).status_code == 429
    assert attempt(mine).status_code == 200
    # A browser with no known-device cookie still shares the address's count.
    assert attempt(client_from(app)).status_code == 429


def test_a_known_device_still_has_its_own_limit(app):
    mine = client_from(app)
    log_in(mine)
    for _ in range(5):
        assert attempt(mine, password='wrong-password').status_code == 401
    assert attempt(mine).status_code == 429


def test_a_known_device_counts_only_for_its_account_and_password(app):
    """A cookie for another account, a forged one, or one from before a password
    change falls back to the shared address count."""
    admin = admin_session(app)
    bob = add_user(app, admin, 'bob')
    mine = client_from(app)
    log_in(mine, 'bob')
    stranger = client_from(app)
    for _ in range(5):
        attempt(stranger, password='wrong-password')
    assert attempt(mine).status_code == 429               # known for bob, not for admin

    forged = client_from(app)
    forged.set_cookie('known_device', mine.get_cookie('known_device').value + 'x')
    for _ in range(5):
        attempt(stranger, username='bob', password='wrong-password')
    assert attempt(forged, username='bob', password='a-secure-password').status_code == 429
    assert attempt(mine, username='bob', password='a-secure-password').status_code == 200

    app.test_client(use_cookies=False).patch(f"/api/users/{bob['id']}", json={'password': 'a-newer-password'},
                                             headers=admin)
    assert attempt(mine, username='bob', password='a-newer-password').status_code == 429


def test_throttle_expires_after_window(app):
    client = client_from(app)
    for _ in range(5):
        attempt(client, password='wrong-password')
    assert attempt(client).status_code == 429
    conn = connect(app)
    conn.execute("UPDATE login_failures SET failed_at = '2000-01-01T00:00:00Z'")
    conn.commit()
    conn.close()
    assert attempt(client).status_code == 200


def test_old_failures_are_pruned(app):
    client = client_from(app)
    conn = connect(app)
    conn.execute("INSERT INTO login_failures (ip, username, failed_at) VALUES ('1.2.3.4', 'x', '2000-01-01T00:00:00Z')")
    conn.commit()
    attempt(client, password='wrong-password')
    rows = conn.execute('SELECT ip FROM login_failures').fetchall()
    conn.close()
    assert [row['ip'] for row in rows] == ['10.0.0.1']


# --- 4. SQLite connection settings ----------------------------------------------

def test_database_uses_wal_and_enforces_foreign_keys(app):
    conn = connect(app)
    try:
        assert conn.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
        assert conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1
        assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == database.BUSY_TIMEOUT_MS
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO cards (title, status, created_at, updated_at, owner_id) "
                         "VALUES ('x', 'todo', 'now', 'now', 9999)")
    finally:
        conn.close()


# --- 5. Atomic card updates -----------------------------------------------------

def test_failed_status_change_rolls_back_field_edits(app, monkeypatch):
    client = client_from(app)
    token = log_in(client)
    card = write(client, 'POST', '/api/cards', token, {'title': 'Original'}).json

    def broken_place(*_args, **_kwargs):
        raise sqlite3.OperationalError('simulated failure during move')

    monkeypatch.setattr(card_repo, '_place', broken_place)
    response = write(client, 'PUT', f"/api/cards/{card['id']}", token,
                     {'title': 'Edited', 'status': 'done'})
    assert response.status_code == 500
    monkeypatch.undo()

    stored = client.get(f"/api/cards/{card['id']}").json
    assert stored['title'] == 'Original' and stored['status'] == 'todo'


def test_moves_and_deletes_keep_positions_dense(app):
    client = client_from(app)
    token = log_in(client)
    ids = [write(client, 'POST', '/api/cards', token, {'title': f'Card {n}'}).json['id'] for n in range(4)]
    write(client, 'PATCH', f'/api/cards/{ids[3]}', token, {'position': 0})
    write(client, 'PUT', f'/api/cards/{ids[0]}', token, {'status': 'done'})
    assert write(client, 'DELETE', f'/api/cards/{ids[1]}', token).status_code == 204

    board = client.get('/api/cards').json
    todo = sorted((c for c in board if c['status'] == 'todo'), key=lambda c: c['position'])
    assert [c['id'] for c in todo] == [ids[3], ids[2]]
    assert [c['position'] for c in todo] == [0, 1]
    assert [(c['id'], c['position']) for c in board if c['status'] == 'done'] == [(ids[0], 0)]
    assert write(client, 'DELETE', '/api/cards/9999', token).status_code == 404
    assert write(client, 'PATCH', '/api/cards/9999', token, {'position': 0}).status_code == 404


# --- 6. Concurrent card creation ------------------------------------------------

def test_concurrent_creates_get_unique_positions(app):
    path = app.config['DATABASE_PATH']
    errors = []

    def worker(worker_id):
        conn = database.connect(path)
        try:
            for n in range(15):
                card_repo.create_card(conn, title=f'w{worker_id}-{n}')
        except Exception as exc:  # surfaced by the assertion below
            errors.append(exc)
        finally:
            conn.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors
    conn = database.connect(path)
    positions = [row[0] for row in conn.execute("SELECT position FROM cards WHERE status = 'todo' ORDER BY position")]
    conn.close()
    assert positions == list(range(60))


def test_new_card_lands_in_the_chosen_column(app):
    """Regression: POST /api/cards ignored "status" and always used To Do."""
    client = app.test_client()
    token = log_in(client)
    headers = {'X-CSRF-Token': token}
    todo = client.post('/api/cards', json={'title': 'Default'}, headers=headers).json
    first = client.post('/api/cards', json={'title': 'Started', 'status': 'in_progress'}, headers=headers).json
    second = client.post('/api/cards', json={'title': 'Also started', 'status': 'in_progress'}, headers=headers).json
    done = client.post('/api/cards', json={'title': 'Finished', 'status': 'done'}, headers=headers).json
    assert todo['status'] == 'todo'
    assert (first['status'], first['position']) == ('in_progress', 0)
    assert (second['status'], second['position']) == ('in_progress', 1)   # appended to that column
    assert done['status'] == 'done'
    assert client.post('/api/cards', json={'title': 'x', 'status': ''}, headers=headers).json['status'] == 'todo'
    bad = client.post('/api/cards', json={'title': 'x', 'status': 'someday'}, headers=headers)
    assert bad.status_code == 400 and 'status must be one of' in bad.json['error']


def test_only_icons_may_be_cached(app):
    """Bookmarks can't keep an icon sent with no-store; everything else stays no-store."""
    client = app.test_client()
    page = client.get('/login')
    icons = set(re.findall(r'href="(/static/[^"]+\.png[^"]*)"', page.get_data(as_text=True)))
    assert icons
    for url in icons:
        response = client.get(url)
        assert response.status_code == 200
        assert response.headers['Cache-Control'] == 'private, max-age=86400'
    for url in ('/login', '/static/css/base.css', '/static/missing.png', '/api/cards'):
        assert client.get(url).headers['Cache-Control'] == 'no-store', url
