"""Sign-in API and your own profile (mounted at /api by app.py)."""

import secrets
from functools import cache

from flask import Blueprint, abort, current_app, g, jsonify, request, send_file, session
from werkzeug.security import check_password_hash, generate_password_hash

from homebase.common.errors import ValidationError
from homebase.common.requests import json_object
from homebase.features import activity, collections, preferences, push
from homebase.features.auth import (
    csrf_token,
    login_retry_after,
    record_login_failure,
    remember_device,
    throttle_key,
)
from homebase.features.users import public_user, record_user_change, validate_email, validate_name

bp = Blueprint('auth', __name__)


@cache
def _dummy_hash():
    """Checked when there is no such account, so a wrong username takes as
    long to refuse as a wrong password and doesn't show which names exist."""
    return generate_password_hash(secrets.token_hex(16))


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
    ip = throttle_key(user)   # the client address, or this browser if it signed in here before
    # Checked before the password, and the same answer whether or not the
    # password would have been right, so a throttled client learns nothing.
    retry_after = login_retry_after(g.conn, ip, username)
    if retry_after:
        minutes = max(1, -(-retry_after // 60))
        response = jsonify(error=f'Too many failed sign-in attempts. Try again in {minutes} minute{"s" if minutes != 1 else ""}.')
        return response, 429, {'Retry-After': str(retry_after)}
    stored = user['password_hash'] if user and user['active'] else _dummy_hash()
    if not check_password_hash(stored, password) or not user or not user['active']:
        record_login_failure(g.conn, ip, username)
        abort(401, description='Invalid username or password.')
    # A successful sign-in clears this client's failures for the account.
    g.conn.execute('DELETE FROM login_failures WHERE ip = ? AND username = ?', (ip, username))
    g.conn.commit()
    session.clear()
    session['user_id'] = user['id']
    session['version'] = user['session_version']
    session.permanent = True
    response = jsonify(user=public_user(user), csrf_token=csrf_token())
    remember_device(response, user)
    return response


@bp.post('/auth/logout')
def logout():
    # This browser stops getting phone notifications for the account.
    device_id = session.get('push_device_id')
    if g.user and device_id is not None:
        push.delete_device(g.conn, g.user['id'], device_id, 'signed out')
    session.clear()
    return '', 204


@bp.get('/auth/me')
def me():
    return jsonify(user=public_user(g.user), csrf_token=csrf_token(),
                   preferences=preferences.get_preferences(g.conn, g.user['id']))


@bp.get('/preferences')
def get_preferences():
    """Your own settings (Home's cog, Edit bottom bar); see preferences.py."""
    return jsonify(preferences.get_preferences(g.conn, g.user['id']))


@bp.patch('/preferences')
def update_preferences():
    """Change some of your settings, e.g. {"tab_order": [...]}; null resets one."""
    return jsonify(preferences.update_preferences(g.conn, g.user['id'], json_object()))


@bp.put('/auth/me/photo')
def set_photo():
    """Your profile photo, cropped by the page: multipart field `photo`."""
    request.max_content_length = collections.MAX_AVATAR_BYTES
    upload = request.files.get('photo')
    if upload is None:
        raise ValidationError('Send the photo as the multipart field “photo”.')
    version = collections.set_avatar(g.conn, g.user['id'], upload.read(), current_app.config['PHOTOS_DIR'])
    activity.record('user.photo', target_user=g.user['username'])
    return jsonify(avatar_photo=version)


@bp.delete('/auth/me/photo')
def remove_photo():
    collections.set_avatar(g.conn, g.user['id'], None, current_app.config['PHOTOS_DIR'])
    activity.record('user.photo_remove', target_user=g.user['username'])
    return jsonify(avatar_photo=None)


@bp.get('/avatars/<int:user_id>/<int:version>')
def avatar(user_id, version):
    """Someone's profile photo; the version in the address changes with each new one."""
    path = collections.avatar_path(current_app.config['PHOTOS_DIR'], user_id, version)
    if not path.exists():
        abort(404, description='No such photo.')
    response = send_file(path, mimetype='image/jpeg')
    response.headers['Cache-Control'] = 'private, max-age=31536000, immutable'
    return response


@bp.patch('/auth/me')
def update_me():
    """Update the signed-in user's own name and email."""
    data = json_object()
    if not data or set(data) - {'name', 'email'}:
        raise ValidationError('Provide name or email.')
    if 'name' in data:
        validate_name(data['name'])
    if 'email' in data:
        validate_email(data['email'])
    user = g.conn.execute('SELECT * FROM users WHERE id = ?', (g.user['id'],)).fetchone()
    name = data['name'] if 'name' in data else user['name']
    email = data['email'] if 'email' in data else user['email']
    g.conn.execute('UPDATE users SET name = ?, email = ? WHERE id = ?', (name, email, user['id']))
    g.conn.commit()
    updated = public_user(g.conn.execute('SELECT * FROM users WHERE id = ?', (user['id'],)).fetchone())
    record_user_change('user.update', dict(user), updated)
    return jsonify(updated)
