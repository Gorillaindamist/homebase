"""Sign-in, account and Activity log helpers shared by the tests."""

import json

from homebase import database
from homebase.features.api_keys import create_api_key

ADMIN_PASSWORD = 'password-12345'   # the admin made by the app fixture (conftest.py)
PASSWORD = 'a-secure-password'      # accounts made with add_user()

NO_CSRF = {'X-CSRF-Token': ''}      # overrides the token sign_in() sends with every request


def key_for(app, username, name=None, permissions=None):
    """A new API key for an account, named after it unless given a name.

    It can do everything a key can, unless given permissions ("read,cards")."""
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        user = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        return create_api_key(conn, user['id'], name or username, permissions)[0]
    finally:
        conn.close()


def bearer(who):
    """Headers for an API key, or the headers from admin_session() unchanged."""
    return who if isinstance(who, dict) else {'Authorization': f'Bearer {who}'}


def _password(username, password):
    return password or (ADMIN_PASSWORD if username == 'admin' else PASSWORD)


def log_in(client, username='admin', password=None):
    """Sign a test client in with a password; returns its CSRF token."""
    token = client.get('/api/auth/csrf').json['csrf_token']
    login = client.post('/api/auth/login', json={'username': username, 'password': _password(username, password)},
                        headers={'X-CSRF-Token': token})
    assert login.status_code == 200, login.json
    return login.json['csrf_token']


def sign_in(app, username='admin', password=None):
    """A browser signed in with a password: cookies kept, the CSRF token sent with every request.

    Send headers=NO_CSRF to leave the token out of one request.
    """
    client = app.test_client()
    client.environ_base['HTTP_X_CSRF_TOKEN'] = log_in(client, username, password)
    return client


def admin_session(app, username='admin', password=ADMIN_PASSWORD):
    """Headers for a password sign-in, the only way to act as an administrator.

    Use them with app.test_client(use_cookies=False): a client with its own
    cookie jar replaces the Cookie header.
    """
    browser = app.test_client()
    token = log_in(browser, username, password)
    cookie = browser.get_cookie('session')
    return {'Cookie': f'session={cookie.value}', 'X-CSRF-Token': token}


def add_user(app, admin, username, role='user', password=PASSWORD):
    """Create an account as an administrator; returns its id and a new API key."""
    response = app.test_client(use_cookies=False).post(
        '/api/users', headers=bearer(admin), json={'username': username, 'password': password, 'role': role})
    assert response.status_code == 201, response.json
    return {'id': response.json['id'], 'key': key_for(app, username)}


def activity_log(app, action=None):
    """The Activity log's entries, oldest first; only those whose action starts with `action` if given."""
    path = app.config['ACTIVITY_LOG_PATH']
    if not path.exists():
        return []
    entries = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [e for e in entries if action is None or e['action'].startswith(action)]
