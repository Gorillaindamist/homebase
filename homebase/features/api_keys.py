"""API keys: one per AI or script, each allowed only some things. Only a hash of each key is stored.

A key's `permissions` is a comma-separated list of PERMISSIONS. NULL is a key
made before permissions existed, or with the create-api-key command: it can do
everything a key can. Either way a key never has administrator rights.

The check runs before every request (auth.py). A change whose endpoint isn't
in _CHANGES is refused to a key with permissions, so a new feature stays closed
to them until someone decides which permission it belongs to.
"""

import hashlib
import secrets

from homebase.common.clock import utcnow_iso
from homebase.common.errors import ValidationError

NAME_MAX_LENGTH = 50

# key: label, in the order the dialog lists them.
PERMISSIONS = {
    'read': 'Read everything its account can see (the board, its notes and reminders)',
    'cards': 'Add and change cards and comments',
    'epics': 'Add and change epics',
    'ideas': 'Add and change its notes',
    'reminders': 'Add and change its reminders',
    'reports': 'Send automation reports',
}

# The only permission of a key made for an integration. Not in the list above: by
# hand it would be useless, as such a key only counts for its own integration.
RUNS = 'runs'

# The permission a change needs, by endpoint, else by blueprint. Reading needs 'read'.
_CHANGES = {
    'cards': 'cards', 'comments': 'cards', 'watchers': 'cards',
    'archive': 'cards', 'archive.archive_epic': 'epics', 'archive.restore_epic': 'epics',
    'epics': 'epics', 'ideas': 'ideas', 'reminders': 'reminders', 'dashboard.leave_note': 'ideas', 'dashboard.close_note': 'ideas',
    'integrations.runs': RUNS, 'integrations.take_request': RUNS, 'integrations.finish_request': RUNS,
    'integrations.progress_request': RUNS, 'integrations.report': RUNS, 'integrations.found': RUNS,
    'automation.report': 'reports', 'automation.review': 'cards', 'automation.dismiss': 'cards',
}


def permission_for(method, endpoint):
    """The permission a request needs, or None if no permission covers it."""
    if method in ('GET', 'HEAD'):
        return 'read'
    return _CHANGES.get(endpoint) or _CHANGES.get(endpoint.partition('.')[0])


def permission_list(stored):
    """A key's permissions as a list, or None for a key that can do everything."""
    return None if stored is None else stored.split(',')


def validate_permissions(value):
    if (not isinstance(value, list) or not value
            or not all(isinstance(item, str) and item in PERMISSIONS for item in value)):
        raise ValidationError('permissions must list at least one of: ' + ', '.join(PERMISSIONS) + '.')
    return ','.join(key for key in PERMISSIONS if key in value)


def validate_key_name(conn, user_id, value, key_id=None):
    """A name that no other key of this account has: it says who made each change."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError('Give the key a name.')
    name = ' '.join(value.split())
    if len(name) > NAME_MAX_LENGTH:
        raise ValidationError(f'A key name must be at most {NAME_MAX_LENGTH} characters.')
    for row in conn.execute('SELECT id, name FROM api_keys WHERE user_id = ?', (user_id,)):
        if row['id'] != key_id and row['name'].casefold() == name.casefold():
            raise ValidationError(f'This account already has a key named {name}.')
    return name


def public_key(row):
    return {**{field: row[field] for field in ('id', 'name', 'prefix', 'created_at', 'last_used_at')},
            'permissions': permission_list(row['permissions'])}


def hash_token(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def add_key(conn, user_id, name, permissions=None):
    """Store a new key for a user (no commit). Returns the plaintext token.

    The plaintext token is shown exactly once; only its SHA-256 hash is
    stored, so a leaked database does not leak usable credentials.
    """
    if conn.execute('SELECT automation FROM users WHERE id = ?', (user_id,)).fetchone()['automation']:
        raise ValidationError('An account with Automation can’t have API keys: Automation is for people, never an AI.')
    token = 'hb_' + secrets.token_urlsafe(32)
    conn.execute(
        'INSERT INTO api_keys (user_id, name, prefix, token_hash, created_at, permissions) VALUES (?, ?, ?, ?, ?, ?)',
        (user_id, name, token[:10], hash_token(token), utcnow_iso(), permissions),
    )
    return token


def create_api_key(conn, user_id, name, permissions=None):
    """Create and commit an API key for a user. Returns (plaintext_token, key_row)."""
    token = add_key(conn, user_id, name, permissions)
    conn.commit()
    row = conn.execute('SELECT * FROM api_keys WHERE token_hash = ?', (hash_token(token),)).fetchone()
    return token, dict(row)


def list_api_keys(conn):
    rows = conn.execute(
        """
        SELECT k.id, k.name, k.prefix, k.created_at, k.last_used_at, k.permissions, u.username
        FROM api_keys k
        JOIN users u ON u.id = k.user_id
        ORDER BY k.id
        """
    ).fetchall()
    return [dict(row) for row in rows]


def revoke_api_key(conn, prefix):
    """Delete the API key with this prefix (list-api-keys shows it; names can repeat).

    Returns how many keys matched; nothing is deleted unless exactly one did.
    """
    matches = conn.execute('SELECT COUNT(*) FROM api_keys WHERE prefix = ?', (prefix,)).fetchone()[0]
    if matches == 1:
        conn.execute('DELETE FROM api_keys WHERE prefix = ?', (prefix,))
        conn.commit()
    return matches
