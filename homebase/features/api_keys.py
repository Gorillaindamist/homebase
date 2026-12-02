"""API keys: one per AI or script. Only a hash of each key is stored."""

import hashlib
import secrets

from homebase.common.clock import utcnow_iso


def hash_token(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def create_api_key(conn, user_id, name):
    """Create an API key for a user. Returns (plaintext_token, key_row).

    The plaintext token is shown exactly once; only its SHA-256 hash is
    stored, so a leaked database does not leak usable credentials.
    """
    token = 'hb_' + secrets.token_urlsafe(32)
    token_hash = hash_token(token)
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
