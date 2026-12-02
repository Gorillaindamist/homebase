"""Category colors: palette validation, auto-assignment, recolor, migration."""
import json
import sqlite3

import pytest

from helpers import admin_session, bearer
from homebase import config, database
from homebase.app import create_app
from homebase.features.auth import create_api_key


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    app = create_app(tmp_path / 'test.db')
    app.config['TESTING'] = True
    result = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
    assert result.exit_code == 0, result.output
    return app


def key_for(app, username, name):
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        user = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        return create_api_key(conn, user['id'], name)[0]
    finally:
        conn.close()


@pytest.fixture
def admin(app):
    return admin_session(app)


def create(client, admin, body):
    return client.post('/api/categories', json=body, headers=bearer(admin))


def test_new_categories_get_distinct_colors_automatically(app, admin):
    client = app.test_client(use_cookies=False)
    colors = [create(client, admin, {'name': f'Cat {i}'}).json['color']
              for i in range(len(config.CATEGORY_COLORS))]
    # The whole palette is used once before any color repeats.
    assert sorted(colors) == sorted(config.CATEGORY_COLORS)
    eleventh = create(client, admin, {'name': 'Cat 10'}).json['color']
    assert eleventh in config.CATEGORY_COLORS


def test_explicit_color_and_validation(app, admin):
    client = app.test_client(use_cookies=False)
    created = create(client, admin, {'name': 'Work', 'color': 'green'})
    assert created.status_code == 201 and created.json['color'] == 'green'
    for bad in ('chartreuse', '#ff0000', 7, ''):
        response = create(client, admin, {'name': f'Bad {bad}', 'color': bad})
        assert response.status_code == 400
        assert 'color must be one of' in response.json['error']
    names = [c['name'] for c in client.get('/api/categories', headers=bearer(admin)).json]
    assert names == ['Work']  # nothing half-created


def test_list_includes_color(app, admin):
    client = app.test_client(use_cookies=False)
    create(client, admin, {'name': 'Home', 'color': 'teal'})
    listed = client.get('/api/categories', headers=bearer(admin)).json
    assert listed[0]['color'] == 'teal' and 'card_count' in listed[0]


def test_recolor_rename_and_both(app, admin):
    client = app.test_client(use_cookies=False)
    cat = create(client, admin, {'name': 'Work', 'color': 'blue'}).json
    url = f"/api/categories/{cat['id']}"

    recolored = client.put(url, json={'color': 'red'}, headers=bearer(admin))
    assert recolored.status_code == 200
    assert (recolored.json['name'], recolored.json['color']) == ('Work', 'red')

    renamed = client.put(url, json={'name': 'Career'}, headers=bearer(admin))
    assert (renamed.json['name'], renamed.json['color']) == ('Career', 'red')  # color kept

    both = client.put(url, json={'name': 'Job', 'color': 'purple'}, headers=bearer(admin))
    assert (both.json['name'], both.json['color']) == ('Job', 'purple')

    assert client.put(url, json={}, headers=bearer(admin)).status_code == 400
    assert client.put(url, json={'color': 'nope'}, headers=bearer(admin)).status_code == 400
    assert client.put('/api/categories/999', json={'color': 'red'}, headers=bearer(admin)).status_code == 404
    final = client.get('/api/categories', headers=bearer(admin)).json[0]
    assert (final['name'], final['color']) == ('Job', 'purple')


def test_rename_still_moves_cards(app, admin):
    client = app.test_client(use_cookies=False)
    cat = create(client, admin, {'name': 'Work'}).json
    card = client.post('/api/cards', json={'title': 'T', 'category': 'Work'}, headers=bearer(admin)).json
    client.put(f"/api/categories/{cat['id']}", json={'name': 'Career', 'color': 'green'}, headers=bearer(admin))
    assert client.get(f"/api/cards/{card['id']}", headers=bearer(admin)).json['category'] == 'Career'


def test_only_admins_can_recolor(app, admin):
    client = app.test_client(use_cookies=False)
    client.post('/api/users', headers=bearer(admin),
                json={'username': 'local-ai', 'password': 'a-secure-password', 'role': 'user'})
    ai = key_for(app, 'local-ai', 'local-ai')
    cat = create(client, admin, {'name': 'Work', 'color': 'blue'}).json
    assert client.put(f"/api/categories/{cat['id']}", json={'color': 'red'}, headers=bearer(ai)).status_code == 403
    assert client.get('/api/categories', headers=bearer(ai)).json[0]['color'] == 'blue'


def test_color_changes_are_logged(app, admin):
    client = app.test_client(use_cookies=False)
    cat = create(client, admin, {'name': 'Work', 'color': 'blue'}).json
    url = f"/api/categories/{cat['id']}"
    client.put(url, json={'color': 'red'}, headers=bearer(admin))
    client.put(url, json={'color': 'red'}, headers=bearer(admin))   # no change, not logged
    client.put(url, json={'name': 'Career', 'color': 'green'}, headers=bearer(admin))
    log = [json.loads(line) for line in app.config['ACTIVITY_LOG_PATH'].read_text().splitlines()]
    assert [e['action'] for e in log] == ['category.create', 'category.recolor', 'category.rename']
    assert log[0]['color'] == 'blue'
    assert log[1]['changes'] == {'color': ['blue', 'red']}
    assert log[2]['changes'] == {'name': ['Work', 'Career'], 'color': ['red', 'green']}


def test_migration_gives_existing_categories_the_original_color(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    path = tmp_path / 'old.db'
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE categories (id INTEGER PRIMARY KEY AUTOINCREMENT, '
                 'name TEXT NOT NULL UNIQUE COLLATE NOCASE, created_at TEXT NOT NULL)')
    conn.execute("INSERT INTO categories (name, created_at) VALUES ('Legacy', '2026-01-01T00:00:00Z')")
    conn.commit()
    conn.close()

    create_app(path)
    create_app(path)  # migrating twice is harmless

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute('SELECT name, color FROM categories').fetchall()
    conn.close()
    assert [(r['name'], r['color']) for r in rows] == [('Legacy', 'indigo')]
