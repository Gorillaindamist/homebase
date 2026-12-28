"""Who is asking: sessions, API keys, CSRF, administrator checks and sign-in throttling.

The endpoints are in routes/auth.py and routes/users.py.
"""
import hmac
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import abort, current_app, g, request, session
from itsdangerous import BadSignature, URLSafeTimedSerializer

from homebase import database
from homebase.common.clock import iso, parse_iso, utcnow_iso
from homebase.features.api_keys import PERMISSIONS, hash_token, permission_for, permission_list

# last_used_at shows whether a key is still in use; the activity log has the
# details. So it is written at most this often per key, not on every request.
KEY_LAST_USED_INTERVAL = timedelta(minutes=5)


def _access_required(access, allowed, refusal):
    """Someone `allowed` says yes to, signed in with a password; API keys are always refused."""
    def decorate(func):
        @wraps(func)
        def wrapped(*args, **kwargs):
            if g.user and 'api_key_id' in g.user.keys():
                abort(403, description='Administrator actions need a browser sign-in. API keys can’t do them.')
            if not g.user or not allowed(g.user):
                abort(403, description=refusal)
            return func(*args, **kwargs)
        wrapped.access = access   # lets the tests find every endpoint that needs it
        return wrapped
    return decorate


admin_required = _access_required('admin', lambda user: user['role'] == 'admin', 'Administrator access required.')
# The Ansible server's jobs: admins, and people an admin gave Automation on top of their role.
automation_required = _access_required('automation', lambda user: user['role'] == 'admin' or user['automation'],
                                       'Administrator or Automation access required.')


def require_key_permission(needed):
    """Refuse an API key that lacks `needed` (None: something no permission covers).

    Runs before every request; a route calls it too when it also changes
    something of another kind, such as making a card from an idea."""
    if 'api_key_id' not in g.user.keys():
        return
    allowed = permission_list(g.user['api_key_permissions'])
    if allowed is None or needed in allowed:
        return
    if needed is None:
        abort(403, description='API keys with chosen permissions can’t do this.')
    if needed not in PERMISSIONS:
        abort(403, description='This API key can’t send results. Only one that Homebase made for an integration can.')
    abort(403, description=f'This API key isn’t allowed to do this. It needs the “{needed}” permission: '
                           f'{PERMISSIONS[needed]}.')


def csrf_token():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def _record_key_use(conn, key_id, last_used_at):
    """Update a key's last_used_at, unless it is recent or the database is busy."""
    if last_used_at is not None:
        last_used = datetime.fromisoformat(last_used_at)
        if datetime.now(timezone.utc) - last_used < KEY_LAST_USED_INTERVAL:
            return
    # Never hold up or fail the request for this: don't wait for another
    # writer, just leave it to the key's next write.
    conn.execute('PRAGMA busy_timeout = 0')
    try:
        conn.execute('UPDATE api_keys SET last_used_at = ? WHERE id = ?', (utcnow_iso(), key_id))
        conn.commit()
    except sqlite3.OperationalError as exc:
        conn.rollback()   # sqlite3 opened a transaction before the UPDATE failed
        if exc.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY:
            raise
    finally:
        conn.execute(f'PRAGMA busy_timeout = {database.BUSY_TIMEOUT_MS}')


# All a dashboard account (a shared screen, not a person) may call: it reads, and never sees anything private.
DASHBOARD_ENDPOINTS = {
    ('GET', 'auth.csrf'), ('POST', 'auth.login'), ('POST', 'auth.logout'), ('GET', 'auth.me'),
    ('GET', 'weather.show'), ('GET', 'dashboard.show'), ('GET', 'dashboard.task'), ('POST', 'dashboard.leave_note'),
    ('GET', 'dashboard.shared_notes'), ('POST', 'dashboard.close_note'), ('GET', 'dashboard.calendar'),
    ('GET', 'dashboard.photos'), ('GET', 'dashboard.photo'), ('GET', 'dashboard.background'),
}


def load_user_and_authorize():
    g.user = None

    # API-key clients (Authorization: Bearer hb_..., or kb_... from before the
    # rename; keys are looked up by hash, so both work) are machines, not browsers:
    # no session cookie, no CSRF token. A Bearer header present but invalid is a
    # hard 401 (never falls back to the session cookie).
    header = request.headers.get('Authorization', '')
    if header.startswith('Bearer '):
        token = header[len('Bearer '):].strip()
        row = None
        if token:
            row = g.conn.execute(
                """
                SELECT u.*, k.id AS api_key_id, k.name AS api_key_name,
                       k.last_used_at AS api_key_last_used_at, k.permissions AS api_key_permissions
                FROM api_keys k
                JOIN users u ON u.id = k.user_id
                WHERE k.token_hash = ?
                """,
                (hash_token(token),),
            ).fetchone()
        if row is None or not row['active']:
            abort(401, description='Invalid API key.')
        if row['role'] == 'dashboard':
            abort(403, description='A dashboard account can’t use API keys.')
        # A key never carries administrator rights, even if its account is (or
        # later becomes) an administrator. This also covers the role checks made
        # outside admin_required, such as deleting someone else's card.
        g.user = {**dict(row), 'role': 'user'}
        if request.endpoint is not None:   # else it's a 404 anyway
            require_key_permission(permission_for(request.method, request.endpoint))
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            _record_key_use(g.conn, row['api_key_id'], row['api_key_last_used_at'])
        return

    user_id = session.get('user_id')
    if user_id is not None:
        user = g.conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
        if user and user['active'] and user['session_version'] == session.get('version'):
            g.user = user
        else:
            session.clear()

    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        expected = session.get('csrf', '')
        supplied = request.headers.get('X-CSRF-Token', '')
        if not expected or not hmac.compare_digest(expected, supplied):
            abort(403, description='Invalid CSRF token.')

    if request.path.startswith('/api/') and request.endpoint not in ('auth.csrf', 'auth.login') and not g.user:
        abort(401, description='Please sign in.')
    if g.user and g.user['role'] == 'dashboard' and request.path.startswith('/api/') \
            and (request.method, request.endpoint) not in DASHBOARD_ENDPOINTS:
        abort(403, description='A dashboard account only shows the dashboard.')


# Login throttling. Failures are counted per client IP and per (IP, username)
# over a sliding window. Counting per pair rather than per username alone
# means someone guessing an account's password from one machine cannot lock
# the real owner out from another. The tighter per-pair limit stops focused
# guessing; the per-IP limit stops one client spraying many usernames.
LOGIN_WINDOW = timedelta(minutes=15)
MAX_FAILURES_PER_ACCOUNT = 5
MAX_FAILURES_PER_IP = 20


def client_ip():
    return request.remote_addr or 'unknown'


# Known devices. Behind rootless Docker (or a proxy) every client can share one
# address, so failures from anyone would lock everyone out. A browser that has
# signed in before gets a signed cookie, and its failures count under its own
# key instead. It never signs anyone in; it only picks which count to use.
DEVICE_COOKIE = 'known_device'
DEVICE_MAX_AGE = timedelta(days=365)


def _device_signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='known-device')


def throttle_key(user):
    """What failed sign-ins for `user` count under: this browser if it is a
    known device for that account, else the client address."""
    try:
        device = _device_signer().loads(request.cookies.get(DEVICE_COOKIE, ''),
                                        max_age=DEVICE_MAX_AGE.total_seconds())
    except BadSignature:   # also missing, expired or from another SECRET_KEY
        return client_ip()
    # session_version goes up on a password, role or active change, which ends it.
    if (user and user['active'] and isinstance(device, dict) and device.get('u') == user['id']
            and device.get('v') == user['session_version']):
        return 'device:' + str(device.get('d'))
    return client_ip()


def remember_device(response, user):
    """Mark this browser as a known device for `user` (after a correct password)."""
    value = _device_signer().dumps({'u': user['id'], 'v': user['session_version'],
                                    'd': secrets.token_urlsafe(16)})
    response.set_cookie(DEVICE_COOKIE, value, max_age=int(DEVICE_MAX_AGE.total_seconds()), httponly=True,
                        samesite='Lax', secure=current_app.config['SESSION_COOKIE_SECURE'])


def login_retry_after(conn, ip, username):
    """Seconds until this client may try again, or 0 if not throttled."""
    now = datetime.now(timezone.utc)
    cutoff = iso(now - LOGIN_WINDOW)
    checks = (
        ('ip = ?', (ip,), MAX_FAILURES_PER_IP),
        ('ip = ? AND username = ?', (ip, username), MAX_FAILURES_PER_ACCOUNT),
    )
    wait = 0
    for where, params, limit in checks:
        rows = conn.execute(
            f'SELECT failed_at FROM login_failures WHERE {where} AND failed_at > ? '
            'ORDER BY failed_at DESC LIMIT ?',
            (*params, cutoff, limit),
        ).fetchall()
        if len(rows) >= limit:
            # Blocked until the oldest of the last `limit` failures ages out.
            oldest = parse_iso(rows[-1]['failed_at'])
            wait = max(wait, int((oldest + LOGIN_WINDOW - now).total_seconds()) + 1)
    return wait


def record_login_failure(conn, ip, username):
    now = datetime.now(timezone.utc)
    conn.execute('DELETE FROM login_failures WHERE failed_at <= ?', (iso(now - LOGIN_WINDOW),))
    conn.execute('INSERT INTO login_failures (ip, username, failed_at) VALUES (?, ?, ?)',
                 (ip, username, iso(now)))
    conn.commit()


