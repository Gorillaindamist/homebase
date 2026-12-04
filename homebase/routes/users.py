"""Account management API (mounted at /api by app.py). Administrators only, except /users/active."""

import secrets
import sqlite3

from flask import Blueprint, abort, g, jsonify
from werkzeug.security import generate_password_hash

from homebase.common.clock import utcnow_iso
from homebase.common.errors import ValidationError
from homebase.common.requests import json_object
from homebase.features import activity, push
from homebase.features.api_keys import hash_token
from homebase.features.auth import admin_required
from homebase.features.users import (
    public_user,
    record_user_change,
    validate_email,
    validate_name,
    validate_password,
    validate_username,
)

bp = Blueprint('users', __name__)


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
            raise ValidationError('Activate this user before creating an API key.')
        old_prefixes = [r['prefix'] for r in g.conn.execute(
            'SELECT prefix FROM api_keys WHERE user_id = ? ORDER BY id', (user_id,))]
        g.conn.execute('DELETE FROM api_keys WHERE user_id = ?', (user_id,))
        g.conn.execute(
            'INSERT INTO api_keys (user_id, name, prefix, token_hash, created_at) VALUES (?, ?, ?, ?, ?)',
            (user_id, user['username'], token[:10], hash_token(token), utcnow_iso()),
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
        raise ValidationError('Role must be admin or user.')
    validate_name(name)
    validate_email(email)
    try:
        cursor = g.conn.execute('INSERT INTO users (username, password_hash, role, created_at, name, email) VALUES (?, ?, ?, ?, ?, ?)',
                                (username, generate_password_hash(password), role, utcnow_iso(), name, email))
        g.conn.commit()
    except sqlite3.IntegrityError:
        g.conn.rollback()
        raise ValidationError('Username already exists.') from None
    created = public_user(g.conn.execute('SELECT * FROM users WHERE id = ?', (cursor.lastrowid,)).fetchone())
    record_user_change('user.create', {}, created)
    return jsonify(created), 201


@bp.patch('/users/<int:user_id>')
@admin_required
def update_user(user_id):
    data = json_object()
    if not data or set(data) - {'role', 'active', 'password', 'name', 'email'}:
        raise ValidationError('Provide role, active, password, name or email.')
    if 'role' in data and data['role'] not in ('admin', 'user'):
        raise ValidationError('Role must be admin or user.')
    if 'active' in data and not isinstance(data['active'], bool):
        raise ValidationError('active must be a boolean.')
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
                raise ValidationError('The last active administrator cannot be deactivated or demoted.')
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
        # Signed out everywhere (deactivated, or new password or role): their
        # phones stop getting notifications too, until they turn them on again.
        removed_devices = push.delete_all_for_user(g.conn, user_id) if changed else []
        g.conn.execute('UPDATE users SET role = ?, active = ?, password_hash = ?, name = ?, email = ?, session_version = session_version + ? WHERE id = ?',
                       (role, int(active), password_hash or user['password_hash'], name, email, int(changed), user_id))
        g.conn.commit()
    except Exception:
        g.conn.rollback()
        raise
    updated = public_user(g.conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone())
    record_user_change('user.update', dict(user), updated, password_changed=password_hash is not None)
    if removed_prefixes:
        activity.record('apikey.remove', target_user=user['username'], revoked_prefixes=removed_prefixes)
    why = 'account deactivated' if not active else 'password changed' if password_hash else 'role changed'
    for device in removed_devices:
        push.log_device('push.device_remove', device, why)
    return jsonify(updated)
