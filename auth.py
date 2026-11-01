"""Authentication and administrator-only account management."""
import hmac
import re
import secrets
import sqlite3
from functools import wraps

import click
from flask import Blueprint, abort, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

import database
from cards import CardValidationError, utcnow_iso

bp = Blueprint('auth', __name__)


def admin_required(func):
    @wraps(func)
    def wrapped(*args, **kwargs):
        if not g.user or g.user['role'] != 'admin':
            abort(403, description='Administrator access required.')
        return func(*args, **kwargs)
    return wrapped


def csrf_token():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def load_user_and_authorize():
    g.user = None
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


def public_user(row):
    return {key: row[key] for key in ('id', 'username', 'role', 'active', 'created_at')}


def json_object():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise CardValidationError('Request body must be a JSON object.')
    return data


@bp.get('/auth/csrf')
def csrf():
    return jsonify(csrf_token=csrf_token())


@bp.post('/auth/login')
def login():
    data = json_object()
    username, password = data.get('username'), data.get('password')
    if not isinstance(username, str) or not isinstance(password, str) or len(username) > 50 or len(password) > 256:
        abort(401, description='Invalid username or password.')
    user = g.conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
    if not user or not user['active'] or not check_password_hash(user['password_hash'], password):
        abort(401, description='Invalid username or password.')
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
    return jsonify([public_user(row) for row in g.conn.execute('SELECT * FROM users ORDER BY username')])


@bp.post('/users')
@admin_required
def create_user():
    data = json_object()
    username, password, role = data.get('username'), data.get('password'), data.get('role')
    validate_username(username)
    validate_password(password)
    if role not in ('admin', 'user'):
        raise CardValidationError('Role must be admin or user.')
    try:
        cursor = g.conn.execute('INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)',
                                (username, generate_password_hash(password), role, utcnow_iso()))
        g.conn.commit()
    except sqlite3.IntegrityError:
        g.conn.rollback()
        raise CardValidationError('Username already exists.') from None
    return jsonify(public_user(g.conn.execute('SELECT * FROM users WHERE id = ?', (cursor.lastrowid,)).fetchone())), 201


@bp.patch('/users/<int:user_id>')
@admin_required
def update_user(user_id):
    data = json_object()
    if not data or set(data) - {'role', 'active', 'password'}:
        raise CardValidationError('Provide role, active or password.')
    if 'role' in data and data['role'] not in ('admin', 'user'):
        raise CardValidationError('Role must be admin or user.')
    if 'active' in data and not isinstance(data['active'], bool):
        raise CardValidationError('active must be a boolean.')
    if 'password' in data:
        validate_password(data['password'])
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
        changed = role != user['role'] or active != bool(user['active']) or password_hash is not None
        g.conn.execute('UPDATE users SET role = ?, active = ?, password_hash = ?, session_version = session_version + ? WHERE id = ?',
                       (role, int(active), password_hash or user['password_hash'], int(changed), user_id))
        g.conn.commit()
    except Exception:
        g.conn.rollback()
        raise
    return jsonify(public_user(g.conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()))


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