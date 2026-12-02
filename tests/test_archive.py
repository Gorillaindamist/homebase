"""Archive: hiding done cards, auto-archive, restore, and export-then-purge."""
import csv
import io
import json
from datetime import datetime, timedelta, timezone

import pytest

from helpers import admin_session, bearer
from homebase import config, database
from homebase.app import create_app
from homebase.features import archive
from homebase.features.auth import create_api_key


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    monkeypatch.setattr(archive, '_last_auto_run', float('inf'))   # no auto-archive unless a test asks
    app = create_app(tmp_path / 'test.db')
    app.config['TESTING'] = True
    result = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
    assert result.exit_code == 0, result.output
    return app


def key_for(app, username):
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        user = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        return create_api_key(conn, user['id'], username)[0]
    finally:
        conn.close()


@pytest.fixture
def ctx(app):
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    client.post('/api/users', headers=bearer(admin),
                json={'username': 'local-ai', 'password': 'a-secure-password', 'role': 'user'})
    return client, admin, key_for(app, 'local-ai')


def make(client, key, title='Old task', status='done', **extra):
    response = client.post('/api/cards', json={'title': title, 'status': status, **extra}, headers=bearer(key))
    assert response.status_code == 201, response.json
    return response.json['id']


def board_ids(client, key):
    return [c['id'] for c in client.get('/api/cards', headers=bearer(key)).json]


def age(app, card_id, days, field='updated_at'):
    stamp = (datetime.now(timezone.utc) - timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ')
    conn = database.connect(app.config['DATABASE_PATH'])
    conn.execute(f'UPDATE cards SET {field} = ? WHERE id = ?', (stamp, card_id))
    conn.commit()
    conn.close()


def test_archive_hides_card_but_keeps_it(ctx):
    client, admin, ai = ctx
    card_id = make(client, admin)
    client.post(f'/api/cards/{card_id}/comments', json={'body': 'note'}, headers=bearer(admin))
    response = client.post(f'/api/cards/{card_id}/archive', headers=bearer(ai))
    assert response.status_code == 200 and response.json['archived_at']
    assert board_ids(client, admin) == []
    listed = client.get('/api/archive', headers=bearer(ai)).json
    assert listed['total'] == 1 and listed['items'][0]['comment_count'] == 1
    assert client.get(f'/api/cards/{card_id}', headers=bearer(admin)).status_code == 200


def test_only_done_cards_can_be_archived(ctx):
    client, admin, _ai = ctx
    card_id = make(client, admin, status='todo')
    response = client.post(f'/api/cards/{card_id}/archive', headers=bearer(admin))
    assert response.status_code == 400
    assert client.post('/api/cards/999/archive', headers=bearer(admin)).status_code == 404


def test_restore_puts_it_back_at_the_end(ctx):
    client, admin, _ai = ctx
    first = make(client, admin, 'a')
    make(client, admin, 'b')
    client.post(f'/api/cards/{first}/archive', headers=bearer(admin))
    restored = client.post(f'/api/archive/{first}/restore', headers=bearer(admin))
    assert restored.status_code == 200 and restored.json['archived_at'] is None
    cards = client.get('/api/cards', headers=bearer(admin)).json
    assert [(c['title'], c['position']) for c in cards] == [('b', 0), ('a', 1)]
    assert client.post(f'/api/archive/{first}/restore', headers=bearer(admin)).status_code == 404


def test_moving_an_archived_card_restores_it(ctx):
    client, admin, _ai = ctx
    card_id = make(client, admin)
    client.post(f'/api/cards/{card_id}/archive', headers=bearer(admin))
    client.put(f'/api/cards/{card_id}', json={'status': 'todo'}, headers=bearer(admin))
    assert board_ids(client, admin) == [card_id]


def test_positions_ignore_archived_cards(ctx):
    client, admin, _ai = ctx
    a = make(client, admin, 'a')
    b = make(client, admin, 'b')
    client.post(f'/api/cards/{a}/archive', headers=bearer(admin))
    c = make(client, admin, 'c')
    positions = {x['id']: x['position'] for x in client.get('/api/cards', headers=bearer(admin)).json}
    assert positions == {b: 0, c: 1}


def test_auto_archive_after_30_days_of_no_changes(app, ctx):
    client, admin, _ai = ctx
    old = make(client, admin, 'old')
    recent = make(client, admin, 'recent')
    open_old = make(client, admin, 'open but old', status='todo')
    age(app, old, 31)
    age(app, recent, 5)
    age(app, open_old, 90)
    archive._last_auto_run = None
    assert sorted(board_ids(client, admin)) == [recent, open_old]   # loading the board runs it
    entries = [json.loads(l) for l in app.config['ACTIVITY_LOG_PATH'].read_text().splitlines()]
    auto = [e for e in entries if e['action'] == 'archive.auto']
    assert auto[0]['card_ids'] == [old] and auto[0]['user'] == 'system'


def test_auto_archive_runs_first_time_soon_after_boot(app, ctx, monkeypatch):
    # The monotonic clock starts near zero at boot (as on a fresh CI runner or
    # a server that just restarted). The first run must still happen.
    client, admin, _ai = ctx
    card_id = make(client, admin)
    age(app, card_id, 40)
    monkeypatch.setattr(archive.time, 'monotonic', lambda: 12.0)
    archive._last_auto_run = None
    assert board_ids(client, admin) == []


def test_auto_archive_is_throttled_and_can_be_off(app, ctx, monkeypatch):
    client, admin, _ai = ctx
    card_id = make(client, admin)
    age(app, card_id, 40)
    archive._last_auto_run = None
    monkeypatch.setattr(config, 'ARCHIVE_AFTER_DAYS', 0)
    assert board_ids(client, admin) == [card_id]
    monkeypatch.setattr(config, 'ARCHIVE_AFTER_DAYS', 30)
    assert board_ids(client, admin) == [card_id]   # ran moments ago; waits for the next window


def test_archive_search_and_paging(ctx):
    client, admin, _ai = ctx
    for title in ('Fix gate', 'Fix fence', 'Mow lawn'):
        client.post(f'/api/cards/{make(client, admin, title)}/archive', headers=bearer(admin))
    found = client.get('/api/archive?q=fix', headers=bearer(admin)).json
    assert found['total'] == 2
    page = client.get('/api/archive?limit=1&offset=1', headers=bearer(admin)).json
    assert page['total'] == 3 and len(page['items']) == 1
    assert client.get('/api/archive?q=100%25', headers=bearer(admin)).json['total'] == 0


def test_purge_exports_then_deletes(app, ctx):
    client, admin, _ai = ctx
    old = make(client, admin, 'old, "quoted"', description='line1\nline2')
    keep = make(client, admin, 'keep')
    client.post(f'/api/cards/{old}/comments', json={'body': 'for the record'}, headers=bearer(admin))
    for card_id in (old, keep):
        client.post(f'/api/cards/{card_id}/archive', headers=bearer(admin))
    age(app, old, 200, field='archived_at')
    cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).date().isoformat()

    preview = client.get(f'/api/archive/purge-preview?before={cutoff}', headers=bearer(admin)).json
    assert preview['count'] == 1
    result = client.post('/api/archive/purge', json={'before': cutoff}, headers=bearer(admin)).json
    assert result['purged'] == 1 and len(result['files']) == 2

    assert client.get(f'/api/cards/{old}', headers=bearer(admin)).status_code == 404
    assert client.get('/api/archive', headers=bearer(admin)).json['total'] == 1

    json_name = next(f for f in result['files'] if f.endswith('.json'))
    exported = json.loads(client.get(f'/api/archive/exports/{json_name}', headers=bearer(admin)).data)
    assert exported['count'] == 1
    assert exported['cards'][0]['card']['title'] == 'old, "quoted"'
    assert exported['cards'][0]['comments'][0]['body'] == 'for the record'
    csv_name = next(f for f in result['files'] if f.endswith('.csv'))
    rows = list(csv.DictReader(io.StringIO(
        client.get(f'/api/archive/exports/{csv_name}', headers=bearer(admin)).data.decode())))
    assert rows[0]['description'] == 'line1\nline2' and 'for the record' in rows[0]['comments']
    names = [e['name'] for e in client.get('/api/archive/exports', headers=bearer(admin)).json]
    assert sorted(names) == sorted(result['files'])
    entries = [json.loads(l) for l in app.config['ACTIVITY_LOG_PATH'].read_text().splitlines()]
    assert any(e['action'] == 'archive.purge' and e['card_ids'] == [old] for e in entries)


def test_purge_with_nothing_old_enough_writes_nothing(app, ctx):
    client, admin, _ai = ctx
    client.post(f'/api/cards/{make(client, admin)}/archive', headers=bearer(admin))
    result = client.post('/api/archive/purge', json={'before': '2000-01-01'}, headers=bearer(admin)).json
    assert result['purged'] == 0 and result['files'] == []
    assert client.get('/api/archive/exports', headers=bearer(admin)).json == []


def test_purge_is_admin_only_and_validated(ctx):
    client, admin, ai = ctx
    assert client.post('/api/archive/purge', json={'before': '2030-01-01'}, headers=bearer(ai)).status_code == 403
    assert client.get('/api/archive/purge-preview?before=2030-01-01', headers=bearer(ai)).status_code == 403
    assert client.get('/api/archive/exports', headers=bearer(ai)).status_code == 403
    assert client.post('/api/archive/purge', json={'before': 'soon'}, headers=bearer(admin)).status_code == 400
    assert client.get('/api/archive/exports/../test.db', headers=bearer(admin)).status_code == 404
    assert client.get('/api/archive/exports/purge-20260101-000000.json', headers=bearer(admin)).status_code == 404


def test_archived_automation_finding_reopens_when_it_recurs(ctx):
    client, admin, ai = ctx
    body = {'source': 'ansible', 'owner': 'admin',
            'findings': [{'fingerprint': 'h:x', 'title': 'disk', 'severity': 'high'}]}
    card_id = client.post('/api/automation/report', json=body, headers=bearer(ai)).json['created'][0]
    client.put(f'/api/cards/{card_id}', json={'status': 'done'}, headers=bearer(admin))
    client.post(f'/api/cards/{card_id}/archive', headers=bearer(admin))
    result = client.post('/api/automation/report', json=body, headers=bearer(ai)).json
    assert result['reopened'] == [card_id]
    card = client.get(f'/api/cards/{card_id}', headers=bearer(admin)).json
    assert card['archived_at'] is None and card['status'] == 'todo'


def test_old_database_gets_archive_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    path = tmp_path / 'old.db'
    create_app(path)
    conn = database.connect(path)
    conn.execute('ALTER TABLE cards DROP COLUMN archived_by')
    conn.execute('ALTER TABLE cards DROP COLUMN archived_at')
    conn.commit()
    conn.close()
    create_app(path)
    conn = database.connect(path)
    columns = {row['name'] for row in conn.execute('PRAGMA table_info(cards)')}
    conn.close()
    assert {'archived_at', 'archived_by'} <= columns
