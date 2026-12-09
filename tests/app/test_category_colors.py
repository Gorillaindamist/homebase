"""Category colors: palette validation, auto-assignment, recolor, migration."""
import sqlite3

import pytest

from helpers import activity_log, add_user, admin_session, bearer
from homebase import config
from homebase.app import create_app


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


def test_category_and_epic_changes_keep_cards_updated_at(app, admin):
    """updated_at times auto-archive, so a recolor, rename or delete must not reset it."""
    client = app.test_client(use_cookies=False)
    cat = create(client, admin, {'name': 'Work', 'color': 'blue'}).json
    epic = client.post('/api/epics', json={'title': 'Q1'}, headers=bearer(admin)).json
    card = client.post('/api/cards', json={'title': 'x', 'category': 'Work', 'epic': epic['id'], 'status': 'done'},
                       headers=bearer(admin)).json
    old = '2026-01-01T00:00:00Z'
    with sqlite3.connect(app.config['DATABASE_PATH']) as conn:
        conn.execute('UPDATE cards SET updated_at = ? WHERE id = ?', (old, card['id']))

    url = f"/api/categories/{cat['id']}"
    client.put(url, json={'color': 'red'}, headers=bearer(admin))
    client.put(url, json={'name': 'Career'}, headers=bearer(admin))
    assert client.get(f"/api/cards/{card['id']}", headers=bearer(admin)).json['category'] == 'Career'
    client.delete(url, headers=bearer(admin))
    client.delete(f"/api/epics/{epic['id']}", headers=bearer(admin))

    after = client.get(f"/api/cards/{card['id']}", headers=bearer(admin)).json
    assert (after['category'], after['epic_id'], after['updated_at']) == (None, None, old)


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
    assert client.get('/api/categories', headers=bearer(admin)).json[0]['card_count'] == 1
    client.put(f"/api/categories/{cat['id']}", json={'name': 'Career', 'color': 'green'}, headers=bearer(admin))
    assert client.get(f"/api/cards/{card['id']}", headers=bearer(admin)).json['category'] == 'Career'
    listed = client.get('/api/categories', headers=bearer(admin)).json
    assert [(c['name'], c['card_count']) for c in listed] == [('Career', 1)]


def test_only_admins_can_recolor(app, admin):
    client = app.test_client(use_cookies=False)
    ai = add_user(app, admin, 'local-ai')['key']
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
    log = activity_log(app)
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
