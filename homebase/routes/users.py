"""Account management API (mounted at /api by app.py). Administrators only, except /users/active."""

import sqlite3

from flask import Blueprint, abort, g, jsonify
from werkzeug.security import generate_password_hash

from homebase import database
from homebase.common.clock import utcnow_iso
from homebase.common.errors import ValidationError
from homebase.common.requests import json_object
from homebase.features import activity, api_keys, preferences, push
from homebase.features.auth import admin_required
from homebase.features.users import (
    public_user,
    record_user_change,
    validate_email,
    validate_name,
    validate_password,
    validate_username,
)

# dashboard: a shared screen such as the kitchen tablet (see features/dashboard.py), not a person.
ROLES = ('admin', 'user', 'dashboard')


def _validate_automation(automation, role):
    """On top of the role: this person may use the Ansible server's jobs. Never an AI, so never with API keys."""
    if not isinstance(automation, bool):
        raise ValidationError('automation must be a boolean.')
    if automation and role == 'dashboard':
        raise ValidationError('A dashboard account can’t have Automation.')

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
        if row['role'] == 'dashboard':
            user['theme'] = preferences.get_preferences(g.conn, row['id'])['theme']
        user_keys = keys.get(row['id'], [])
        newest = user_keys[-1] if user_keys else None
        user['api_key'] = None if newest is None else {
            'prefix': newest['prefix'], 'created_at': newest['created_at'],
            'last_used_at': max((key['last_used_at'] for key in user_keys if key['last_used_at']), default=None),
            'count': len(user_keys),
        }
        users.append(user)
    return jsonify(users)


def _user_or_404(user_id):
    user = g.conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    return user or abort(404, description='User not found.')


def _key_or_404(key_id):
    key = g.conn.execute('SELECT k.*, u.username FROM api_keys k JOIN users u ON u.id = k.user_id WHERE k.id = ?',
                         (key_id,)).fetchone()
    return key or abort(404, description='API key not found.')


@bp.get('/users/<int:user_id>/api-keys')
@admin_required
def list_user_keys(user_id):
    """The account's keys (never the keys themselves), and every permission there is."""
    _user_or_404(user_id)
    rows = g.conn.execute('SELECT * FROM api_keys WHERE user_id = ? ORDER BY id', (user_id,))
    return jsonify(keys=[api_keys.public_key(row) for row in rows],
                   permissions=[{'key': key, 'label': label} for key, label in api_keys.PERMISSIONS.items()])


@bp.post('/users/<int:user_id>/api-keys')
@admin_required
def create_user_key(user_id):
    """{"name": ..., "permissions": [...]}: add a key; the account's other keys stay.

    The token is in this response only; just its hash is stored.
    """
    data = json_object()
    with database.transaction(g.conn):
        user = _user_or_404(user_id)
        if not user['active']:
            # It would start working by itself when the account is activated.
            raise ValidationError('Activate this user before creating an API key.')
        if user['role'] == 'dashboard':
            raise ValidationError('A dashboard account can’t have API keys.')
        name = api_keys.validate_key_name(g.conn, user_id, data.get('name'))
        permissions = api_keys.validate_permissions(data.get('permissions'))
        token = api_keys.add_key(g.conn, user_id, name, permissions)
    activity.record('apikey.create', target_user=user['username'], name=name, prefix=token[:10],
                    permissions=permissions)
    return jsonify(token=token, name=name, prefix=token[:10], permissions=permissions.split(',')), 201


@bp.patch('/api-keys/<int:key_id>')
@admin_required
def update_key(key_id):
    """Rename a key or change its permissions, from its next request on."""
    data = json_object()
    if not data or set(data) - {'name', 'permissions'}:
        raise ValidationError('Provide name or permissions.')
    with database.transaction(g.conn):
        key = _key_or_404(key_id)
        if key['permissions'] == api_keys.RUNS:
            raise ValidationError('This key belongs to an integration. Manage it on the Systems page.')
        name = (api_keys.validate_key_name(g.conn, key['user_id'], data['name'], key_id)
                if 'name' in data else key['name'])
        permissions = (api_keys.validate_permissions(data['permissions'])
                       if 'permissions' in data else key['permissions'])
        g.conn.execute('UPDATE api_keys SET name = ?, permissions = ? WHERE id = ?', (name, permissions, key_id))
    changes = {}
    if name != key['name']:
        changes['name'] = [key['name'], name]
    if permissions != key['permissions']:
        changes['permissions'] = [key['permissions'] or 'everything', permissions]
    if changes:
        activity.record('apikey.update', target_user=key['username'], name=name, prefix=key['prefix'],
                        changes=changes)
    return jsonify(api_keys.public_key(_key_or_404(key_id)))


@bp.delete('/api-keys/<int:key_id>')
@admin_required
def revoke_key(key_id):
    """Delete one key. It stops working at once; the account's other keys stay."""
    with database.transaction(g.conn):
        key = _key_or_404(key_id)
        g.conn.execute('DELETE FROM api_keys WHERE id = ?', (key_id,))
    activity.record('apikey.revoke', target_user=key['username'], name=key['name'], prefix=key['prefix'])
    return '', 204


@bp.get('/users/active')
def list_active_users():
    """Lightweight active-user list (id/username/name) for owner pickers.

    Readable by any signed-in user, unlike /users (admin only); deactivated
    users are excluded so they cannot be assigned new work.
    """
    rows = g.conn.execute(
        "SELECT id, username, name FROM users WHERE active = 1 AND role != 'dashboard' ORDER BY username"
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
    if role not in ROLES:
        raise ValidationError('Role must be admin, user or dashboard.')
    automation = data.get('automation', False)
    _validate_automation(automation, role)
    validate_name(name)
    validate_email(email)
    try:
        cursor = g.conn.execute('INSERT INTO users (username, password_hash, role, automation, created_at, name, email) VALUES (?, ?, ?, ?, ?, ?, ?)',
                                (username, generate_password_hash(password), role, int(automation), utcnow_iso(), name, email))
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
    if not data or set(data) - {'role', 'automation', 'active', 'password', 'name', 'email', 'theme'}:
        raise ValidationError('Provide role, automation, active, password, name, email or (a dashboard) theme.')
    if 'role' in data and data['role'] not in ROLES:
        raise ValidationError('Role must be admin, user or dashboard.')
    if 'active' in data and not isinstance(data['active'], bool):
        raise ValidationError('active must be a boolean.')
    if 'password' in data:
        validate_password(data['password'])
    if 'name' in data:
        validate_name(data['name'])
    if 'email' in data:
        validate_email(data['email'])
    password_hash = generate_password_hash(data['password']) if 'password' in data else None
    with database.transaction(g.conn):
        user = g.conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
        if not user:
            abort(404, description='User not found.')
        role = data.get('role', user['role'])
        active = data.get('active', bool(user['active']))
        if 'theme' in data:
            if role != 'dashboard':
                raise ValidationError('Only a dashboard account has a theme set here; people pick theirs in Themes.')
            old_theme = preferences.get_preferences(g.conn, user_id)['theme']
            preferences.set_theme(g.conn, user_id, data['theme'])
        automation = data.get('automation', bool(user['automation']))
        _validate_automation(automation, role)
        if automation and not user['automation'] and g.conn.execute(
                'SELECT 1 FROM api_keys WHERE user_id = ?', (user_id,)).fetchone():
            raise ValidationError('This account has API keys, so it may be an AI’s. Automation is for people: revoke its keys first.')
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
        g.conn.execute('UPDATE users SET role = ?, automation = ?, active = ?, password_hash = ?, name = ?, email = ?, session_version = session_version + ? WHERE id = ?',
                       (role, int(automation), int(active), password_hash or user['password_hash'], name, email, int(changed), user_id))
    updated = public_user(g.conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone())
    record_user_change('user.update', dict(user), updated, password_changed=password_hash is not None)
    if 'theme' in data:
        updated['theme'] = data['theme']
        if data['theme'] != old_theme:
            activity.record('user.update', target_user=user['username'], changes={'theme': [old_theme, data['theme']]})
    if removed_prefixes:
        activity.record('apikey.remove', target_user=user['username'], revoked_prefixes=removed_prefixes)
    why = 'account deactivated' if not active else 'password changed' if password_hash else 'role changed'
    for device in removed_devices:
        push.log_device('push.device_remove', device, why)
    return jsonify(updated)
