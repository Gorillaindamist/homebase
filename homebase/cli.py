"""Commands: flask --app app:create_app create-admin, create-api-key, list-api-keys, revoke-api-key."""

import click
from werkzeug.security import generate_password_hash

from homebase import database
from homebase.common.clock import utcnow_iso
from homebase.common.errors import ValidationError
from homebase.features.api_keys import create_api_key, list_api_keys, revoke_api_key
from homebase.features.users import validate_password, validate_username


def register_cli(app):
    @app.cli.command('create-admin')
    @click.argument('username')
    @click.password_option(confirmation_prompt=True)
    def create_admin(username, password):
        """Create the first administrator (only when no users exist)."""
        try:
            validate_username(username)
            validate_password(password)
        except ValidationError as exc:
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
            try:
                token, _ = create_api_key(conn, user['id'], name)
            except ValidationError as exc:
                raise click.ClickException(str(exc)) from None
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
                       f"created={key['created_at']}  last_used={last_used}  can={key['permissions'] or 'everything'}")

    @app.cli.command('revoke-api-key')
    @click.argument('prefix')
    def revoke_api_key_cli(prefix):
        """Revoke one API key by its prefix (as list-api-keys shows it, e.g. hb_AbC1234)."""
        prefix = prefix.rstrip('…')
        conn = database.connect(app.config['DATABASE_PATH'])
        try:
            matches = revoke_api_key(conn, prefix)
        finally:
            conn.close()
        if matches == 0:
            raise click.ClickException(f"No API key with prefix {prefix!r}. See list-api-keys.")
        if matches > 1:
            raise click.ClickException(f"{matches} keys have prefix {prefix!r}; none was revoked. "
                                       "Revoke it by name in User Mgmt instead.")
        click.echo(f"API key {prefix} revoked.")
