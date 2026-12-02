"""Authentication and administrator-only account management."""
import hashlib
import hmac
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import wraps

import click
from flask import Blueprint, abort, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from homebase import database
from homebase.features import activity
from homebase.features.cards import CardValidationError, utcnow_iso

bp = Blueprint('auth', __name__)

# last_used_at shows whether a key is still in use; the activity log has the
# details. So it is written at most this often per key, not on every request.
KEY_LAST_USED_INTERVAL = timedelta(minutes=5)


def admin_required(func):
    """An administrator signed in with a password; API keys are always refused."""
    @wraps(func)
    def wrapped(*args, **kwargs):
        if g.user and 'api_key_id' in g.user.keys():
            abort(403, description='Administrator actions need a browser sign-in. API keys can’t do them.')
        if not g.user or g.user['role'] != 'admin':
            abort(403, description='Administrator access required.')
        return func(*args, **kwargs)
    wrapped.admin_only = True   # lets the tests find every administrator endpoint
    return wrapped


def csrf_token():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def _token_hash(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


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
                       k.last_used_at AS api_key_last_used_at
                FROM api_keys k
                JOIN users u ON u.id = k.user_id
                WHERE k.token_hash = ?
                """,
                (_token_hash(token),),
            ).fetchone()
        if row is None or not row['active']:
            abort(401, description='Invalid API key.')
        # A key never carries administrator rights, even if its account is (or
        # later becomes) an administrator. This also covers the role checks made
        # outside admin_required, such as deleting someone else's card.
        g.user = {**dict(row), 'role': 'user'}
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


def validate_password(password):
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise CardValidationError('Password must contain 12 to 256 characters.')


def validate_username(username):
    if not isinstance(username, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{3,50}', username):
        raise CardValidationError('Username must be 3–50 letters, numbers, dots, underscores or hyphens.')


EMAIL_RE = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')


def validate_name(name):
    if not isinstance(name, str) or len(name) > 100:
        raise CardValidationError('Name must be 100 characters or fewer.')


def validate_email(email):
    if not isinstance(email, str) or len(email) > 254:
        raise CardValidationError('Email must be a valid address.')
    if email and not EMAIL_RE.fullmatch(email):
        raise CardValidationError('Email must be a valid address.')


def public_user(row):
    return {key: row[key] for key in ('id', 'username', 'name', 'email', 'role', 'active', 'created_at')}


def json_object():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise CardValidationError('Request body must be a JSON object.')
    return data


# Login throttling. Failures are counted per client IP and per (IP, username)
# over a sliding window. Counting per pair rather than per username alone
# means someone guessing an account's password from one machine cannot lock
# the real owner out from another. The tighter per-pair limit stops focused
# guessing; the per-IP limit stops one client spraying many usernames.
LOGIN_WINDOW = timedelta(minutes=15)
MAX_FAILURES_PER_ACCOUNT = 5
MAX_FAILURES_PER_IP = 20


def _iso(moment):
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ')


def _client_ip():
    return request.remote_addr or 'unknown'


def _login_retry_after(conn, ip, username):
    """Seconds until this client may try again, or 0 if not throttled."""
    now = datetime.now(timezone.utc)
    cutoff = _iso(now - LOGIN_WINDOW)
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
            oldest = datetime.strptime(rows[-1]['failed_at'], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
            wait = max(wait, int((oldest + LOGIN_WINDOW - now).total_seconds()) + 1)
    return wait


def _record_login_failure(conn, ip, username):
    now = datetime.now(timezone.utc)
    conn.execute('DELETE FROM login_failures WHERE failed_at <= ?', (_iso(now - LOGIN_WINDOW),))
    conn.execute('INSERT INTO login_failures (ip, username, failed_at) VALUES (?, ?, ?)',
                 (ip, username, _iso(now)))
    conn.commit()


@bp.get('/auth/csrf')
def csrf():
    return jsonify(csrf_token=csrf_token())


@bp.post('/auth/login')
def login():
    data = json_object()
    username, password = data.get('username'), data.get('password')
    if not isinstance(username, str) or not isinstance(password, str) or len(username) > 50 or len(password) > 256:
        abort(401, description='Invalid username or password.')
    ip = _client_ip()
    # Checked before the password, and the same answer whether or not the
    # password would have been right, so a throttled client learns nothing.
    retry_after = _login_retry_after(g.conn, ip, username)
    if retry_after:
        minutes = max(1, -(-retry_after // 60))
        response = jsonify(error=f'Too many failed sign-in attempts. Try again in {minutes} minute{"s" if minutes != 1 else ""}.')
        return response, 429, {'Retry-After': str(retry_after)}
    user = g.conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
    if not user or not user['active'] or not check_password_hash(user['password_hash'], password):
        _record_login_failure(g.conn, ip, username)
        abort(401, description='Invalid username or password.')
    # A successful sign-in clears this client's failures for the account.
    g.conn.execute('DELETE FROM login_failures WHERE ip = ? AND username = ?', (ip, username))
    g.conn.commit()
    session.clear()
    session['user_id'] = user['id']
    session['version'] = user['session_version']
    session.permanent = True
    return jsonify(user=public_user(user), csrf_token=csrf_token())


@bp.post('/auth/logout')
def logout():
    session.clear()
    return '', 204


@bp.get('/auth/me')
def me():
    return jsonify(user=public_user(g.user), csrf_token=csrf_token())


@bp.get('/users')
@admin_required
def list_users():
    keys = {}
    for key in g.conn.execute('SELECT user_id, prefix, created_at, last_used_at FROM api_keys ORDER BY id'):
        keys.setdefault(key['user_id'], []).append(key)
    users = []
    for row in g.conn.execute('SELECT * FROM users ORDER BY username'):
        user = public_user(row)
        user_keys = keys.get(row['id'], [])
        newest = user_keys[-1] if user_keys else None
        user['api_key'] = None if newest is None else {
            'prefix': newest['prefix'], 'created_at': newest['created_at'],
            'last_used_at': newest['last_used_at'], 'count': len(user_keys),
        }
        users.append(user)
    return jsonify(users)


@bp.post('/users/<int:user_id>/api-key')
@admin_required
def reset_user_api_key(user_id):
    """Replace every API key the user has with one new key (named after them).

    The old keys stop working immediately. The new token is in this response
    only; just its hash is stored.
    """
    token = 'hb_' + secrets.token_urlsafe(32)
    try:
        g.conn.execute('BEGIN IMMEDIATE')
        user = g.conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
        if not user:
            g.conn.rollback()
            abort(404, description='User not found.')
        if not user['active']:
            # It would start working by itself when the account is activated.
            raise CardValidationError('Activate this user before creating an API key.')
        old_prefixes = [r['prefix'] for r in g.conn.execute(
            'SELECT prefix FROM api_keys WHERE user_id = ? ORDER BY id', (user_id,))]
        g.conn.execute('DELETE FROM api_keys WHERE user_id = ?', (user_id,))
        g.conn.execute(
            'INSERT INTO api_keys (user_id, name, prefix, token_hash, created_at) VALUES (?, ?, ?, ?, ?)',
            (user_id, user['username'], token[:10], _token_hash(token), utcnow_iso()),
        )
        g.conn.commit()
    except Exception:
        g.conn.rollback()
        raise
    activity.record('apikey.reset', target_user=user['username'],
                    new_prefix=token[:10], revoked_prefixes=old_prefixes)
    return jsonify(token=token, name=user['username'], prefix=token[:10],
                   revoked=len(old_prefixes)), 201


@bp.get('/users/active')
def list_active_users():
    """Lightweight active-user list (id/username/name) for owner pickers.

    Readable by any signed-in user, unlike /users (admin only); deactivated
    users are excluded so they cannot be assigned new work.
    """
    rows = g.conn.execute(
        'SELECT id, username, name FROM users WHERE active = 1 ORDER BY username'
    ).fetchall()
    return jsonify([dict(row) for row in rows])


@bp.post('/users')
@admin_required
def create_user():
    data = json_object()
    username, password, role = data.get('username'), data.get('password'), data.get('role')
    name, email = data.get('name', ''), data.get('email', '')
    validate_username(username)
    validate_password(password)
    if role not in ('admin', 'user'):
        raise CardValidationError('Role must be admin or user.')
    validate_name(name)
    validate_email(email)
    try:
        cursor = g.conn.execute('INSERT INTO users (username, password_hash, role, created_at, name, email) VALUES (?, ?, ?, ?, ?, ?)',
                                (username, generate_password_hash(password), role, utcnow_iso(), name, email))
        g.conn.commit()
    except sqlite3.IntegrityError:
        g.conn.rollback()
        raise CardValidationError('Username already exists.') from None
    return jsonify(public_user(g.conn.execute('SELECT * FROM users WHERE id = ?', (cursor.lastrowid,)).fetchone())), 201


@bp.patch('/users/<int:user_id>')
@admin_required
def update_user(user_id):
    data = json_object()
    if not data or set(data) - {'role', 'active', 'password', 'name', 'email'}:
        raise CardValidationError('Provide role, active, password, name or email.')
    if 'role' in data and data['role'] not in ('admin', 'user'):
        raise CardValidationError('Role must be admin or user.')
    if 'active' in data and not isinstance(data['active'], bool):
        raise CardValidationError('active must be a boolean.')
    if 'password' in data:
        validate_password(data['password'])
    if 'name' in data:
        validate_name(data['name'])
    if 'email' in data:
        validate_email(data['email'])
    password_hash = generate_password_hash(data['password']) if 'password' in data else None
    try:
        g.conn.execute('BEGIN IMMEDIATE')
        user = g.conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
        if not user:
            g.conn.rollback()
            abort(404, description='User not found.')
        role = data.get('role', user['role'])
        active = data.get('active', bool(user['active']))
        if user['role'] == 'admin' and user['active'] and (role != 'admin' or not active):
            count = g.conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1").fetchone()[0]
            if count <= 1:
                raise CardValidationError('The last active administrator cannot be deactivated or demoted.')
        # Name/email edits are cosmetic: they never invalidate sessions.
        changed = role != user['role'] or active != bool(user['active']) or password_hash is not None
        name = data['name'] if 'name' in data else user['name']
        email = data['email'] if 'email' in data else user['email']
        # Deactivating deletes the user's API keys. Activating does too: accounts
        # deactivated before this rule may still have keys that would come back.
        removed_prefixes = []
        if 'active' in data and not (active and user['active']):
            removed_prefixes = [r['prefix'] for r in g.conn.execute(
                'SELECT prefix FROM api_keys WHERE user_id = ? ORDER BY id', (user_id,))]
            g.conn.execute('DELETE FROM api_keys WHERE user_id = ?', (user_id,))
        g.conn.execute('UPDATE users SET role = ?, active = ?, password_hash = ?, name = ?, email = ?, session_version = session_version + ? WHERE id = ?',
                       (role, int(active), password_hash or user['password_hash'], name, email, int(changed), user_id))
        g.conn.commit()
    except Exception:
        g.conn.rollback()
        raise
    if removed_prefixes:
        activity.record('apikey.remove', target_user=user['username'], revoked_prefixes=removed_prefixes)
    return jsonify(public_user(g.conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()))


@bp.patch('/auth/me')
def update_me():
    """Update the signed-in user's own name and email."""
    data = json_object()
    if not data or set(data) - {'name', 'email'}:
        raise CardValidationError('Provide name or email.')
    if 'name' in data:
        validate_name(data['name'])
    if 'email' in data:
        validate_email(data['email'])
    user = g.conn.execute('SELECT * FROM users WHERE id = ?', (g.user['id'],)).fetchone()
    name = data['name'] if 'name' in data else user['name']
    email = data['email'] if 'email' in data else user['email']
    g.conn.execute('UPDATE users SET name = ?, email = ? WHERE id = ?', (name, email, user['id']))
    g.conn.commit()
    return jsonify(public_user(g.conn.execute('SELECT * FROM users WHERE id = ?', (user['id'],)).fetchone()))


def create_api_key(conn, user_id, name):
    """Create an API key for a user. Returns (plaintext_token, key_row).

    The plaintext token is shown exactly once; only its SHA-256 hash is
    stored, so a leaked database does not leak usable credentials.
    """
    token = 'hb_' + secrets.token_urlsafe(32)
    token_hash = _token_hash(token)
    conn.execute(
        'INSERT INTO api_keys (user_id, name, prefix, token_hash, created_at) VALUES (?, ?, ?, ?, ?)',
        (user_id, name, token[:10], token_hash, utcnow_iso()),
    )
    conn.commit()
    row = conn.execute('SELECT * FROM api_keys WHERE token_hash = ?', (token_hash,)).fetchone()
    return token, dict(row)


def list_api_keys(conn):
    rows = conn.execute(
        """
        SELECT k.id, k.name, k.prefix, k.created_at, k.last_used_at, u.username
        FROM api_keys k
        JOIN users u ON u.id = k.user_id
        ORDER BY k.id
        """
    ).fetchall()
    return [dict(row) for row in rows]


def revoke_api_key(conn, name):
    """Delete an API key by name. Returns False if no such key exists."""
    cursor = conn.execute('DELETE FROM api_keys WHERE name = ?', (name,))
    conn.commit()
    return cursor.rowcount > 0


def register_cli(app):
    @app.cli.command('create-admin')
    @click.argument('username')
    @click.password_option(confirmation_prompt=True)
    def create_admin(username, password):
        """Create the first administrator (only when no users exist)."""
        try:
            validate_username(username)
            validate_password(password)
        except CardValidationError as exc:
            raise click.ClickException(str(exc)) from exc
        conn = database.connect(app.config['DATABASE_PATH'])
        try:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM users LIMIT 1').fetchone():
                raise click.ClickException('Users already exist; manage accounts as an administrator.')
            conn.execute('INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)',
                         (username, generate_password_hash(password), 'admin', utcnow_iso()))
            conn.commit()
        finally:
            conn.close()
        click.echo('Administrator created.')

    @app.cli.command('create-api-key')
    @click.argument('username', default='admin')
    @click.argument('name', default='default')
    def create_api_key_cli(username, name):
        """Create an API key for a user (defaults: admin / default).

        Prints the plaintext token once; only its hash is stored.
        """
        conn = database.connect(app.config['DATABASE_PATH'])
        try:
            user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
            if user is None:
                raise click.ClickException(f"User {username!r} not found.")
            if not user['active']:
                raise click.ClickException(f"User {username!r} is deactivated.")
            token, _ = create_api_key(conn, user['id'], name)
        finally:
            conn.close()
        click.echo(f"API key {name!r} created for user {username!r}.")
        click.echo(token)
        click.echo('Store this token now; it is shown only once.')

    @app.cli.command('list-api-keys')
    def list_api_keys_cli():
        """List all API keys (tokens are never shown again)."""
        conn = database.connect(app.config['DATABASE_PATH'])
        try:
            keys = list_api_keys(conn)
        finally:
            conn.close()
        if not keys:
            click.echo('No API keys.')
            return
        for key in keys:
            last_used = key['last_used_at'] or 'never'
            click.echo(f"{key['name']}  user={key['username']}  prefix={key['prefix']}…  "
                       f"created={key['created_at']}  last_used={last_used}")

    @app.cli.command('revoke-api-key')
    @click.argument('name')
    def revoke_api_key_cli(name):
        """Revoke an API key by name."""
        conn = database.connect(app.config['DATABASE_PATH'])
        try:
            revoked = revoke_api_key(conn, name)
        finally:
            conn.close()
        if not revoked:
            raise click.ClickException(f"No API key named {name!r}.")
        click.echo(f"API key {name!r} revoked.")