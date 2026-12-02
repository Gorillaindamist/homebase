"""Sign-in helpers shared by the tests."""

from homebase import database
from homebase.features.api_keys import create_api_key


def key_for(app, username, name=None):
    """A new API key for an account, named after it unless given a name."""
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        user = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        return create_api_key(conn, user['id'], name or username)[0]
    finally:
        conn.close()


def bearer(who):
    """Headers for an API key, or the headers from admin_session() unchanged."""
    return who if isinstance(who, dict) else {'Authorization': f'Bearer {who}'}


def admin_session(app, username='admin', password='password-12345'):
    """Headers for a password sign-in, the only way to act as an administrator.

    Use them with app.test_client(use_cookies=False): a client with its own
    cookie jar replaces the Cookie header.
    """
    browser = app.test_client()
    token = browser.get('/api/auth/csrf').json['csrf_token']
    login = browser.post('/api/auth/login', json={'username': username, 'password': password},
                         headers={'X-CSRF-Token': token})
    assert login.status_code == 200, login.json
    cookie = browser.get_cookie('session')
    return {'Cookie': f'session={cookie.value}', 'X-CSRF-Token': login.json['csrf_token']}
