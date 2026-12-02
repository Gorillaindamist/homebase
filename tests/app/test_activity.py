"""Activity log: attribution, change diffs, size cap, and multi-process safety."""
import json
import multiprocessing

from helpers import admin_session, bearer, key_for
from homebase import config
from homebase.features import activity


def make_ai(app, admin_token, username):
    response = app.test_client(use_cookies=False).post(
        '/api/users', headers=bearer(admin_token),
        json={'username': username, 'password': 'a-secure-password', 'role': 'user'})
    assert response.status_code == 201, response.json
    return key_for(app, username, username)


def entries(app):
    path = app.config['ACTIVITY_LOG_PATH']
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_log_lives_next_to_database(app):
    assert app.config['ACTIVITY_LOG_PATH'] == app.config['DATABASE_PATH'].parent / 'activity.log'


def test_card_changes_are_attributed_to_each_ai(app):
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    claude = make_ai(app, admin, 'claude')
    local_ai = make_ai(app, admin, 'local-ai')

    card = client.post('/api/cards', json={'title': 'Write report', 'priority': 'low'},
                       headers=bearer(claude)).json
    assert client.put(f"/api/cards/{card['id']}", json={'priority': 'high', 'description': 'Q3'},
                      headers=bearer(local_ai)).status_code == 200
    assert client.patch(f"/api/cards/{card['id']}", json={'status': 'done', 'position': 0},
                        headers=bearer(local_ai)).status_code == 200
    # A no-op update writes nothing.
    assert client.put(f"/api/cards/{card['id']}", json={'priority': 'high'},
                      headers=bearer(claude)).status_code == 200
    assert client.delete(f"/api/cards/{card['id']}", headers=bearer(admin)).status_code == 204

    log = [e for e in entries(app) if e['action'].startswith('card.')]
    assert [(e['action'], e['user'], e['via']) for e in log] == [
        ('card.create', 'claude', 'api-key:claude'),
        ('card.update', 'local-ai', 'api-key:local-ai'),
        ('card.move', 'local-ai', 'api-key:local-ai'),
        ('card.delete', 'admin', 'browser'),
    ]
    assert all(e['card_id'] == card['id'] for e in log)
    assert log[0]['changes']['title'] == [None, 'Write report']
    assert log[1]['changes'] == {'priority': ['low', 'high'], 'description': ['', 'Q3']}
    assert log[2]['changes']['status'] == ['todo', 'done']
    # The delete keeps the full card for recovery.
    assert log[3]['card']['title'] == 'Write report'
    assert log[3]['card']['description'] == 'Q3'


def test_browser_session_is_logged_as_browser(app):
    client = app.test_client()
    token = client.get('/api/auth/csrf').json['csrf_token']
    login = client.post('/api/auth/login', json={'username': 'admin', 'password': 'password-12345'},
                        headers={'X-CSRF-Token': token})
    assert login.status_code == 200
    token = login.json['csrf_token']
    assert client.post('/api/cards', json={'title': 'By hand'},
                       headers={'X-CSRF-Token': token}).status_code == 201
    assert [(e['user'], e['via']) for e in entries(app)] == [('admin', 'browser')]


def test_category_changes_are_logged(app):
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    created = client.post('/api/categories', json={'name': 'Work'}, headers=bearer(admin)).json
    client.put(f"/api/categories/{created['id']}", json={'name': 'Office'}, headers=bearer(admin))
    client.delete(f"/api/categories/{created['id']}", headers=bearer(admin))
    log = entries(app)
    assert [e['action'] for e in log] == ['category.create', 'category.rename', 'category.delete']
    assert log[1]['changes'] == {'name': ['Work', 'Office']}
    assert log[2]['name'] == 'Office'


def test_account_changes_are_logged_without_passwords(app):
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    user = client.post('/api/users', headers=admin, json={
        'username': 'bob', 'password': 'first-secret-pass', 'role': 'user', 'name': 'Bob'}).json
    url = f"/api/users/{user['id']}"
    client.patch(url, headers=admin, json={'role': 'admin', 'password': 'second-secret-pass'})
    client.patch(url, headers=admin, json={'role': 'admin'})          # changes nothing
    client.patch(url, headers=admin, json={'role': 'nonsense'})       # 400
    client.patch(url, headers=admin, json={'active': False})
    assert client.patch('/api/auth/me', headers=admin, json={'name': 'Ann'}).status_code == 200

    log = entries(app)
    assert [(e['action'], e['user'], e['target_user']) for e in log] == [
        ('user.create', 'admin', 'bob'), ('user.update', 'admin', 'bob'),
        ('user.update', 'admin', 'bob'), ('user.update', 'admin', 'admin')]
    assert log[0]['changes'] == {'name': [None, 'Bob'], 'role': [None, 'user'], 'active': [None, 1]}
    assert log[1]['changes'] == {'role': ['user', 'admin']} and log[1]['password_changed'] is True
    assert log[2]['changes'] == {'active': [1, 0]} and 'password_changed' not in log[2]
    assert log[3]['changes'] == {'name': [None, 'Ann']}
    raw = app.config['ACTIVITY_LOG_PATH'].read_text()
    assert 'secret-pass' not in raw and 'scrypt' not in raw and 'pbkdf2' not in raw


def test_failed_requests_and_reads_are_not_logged(app):
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    claude = make_ai(app, admin, 'claude')
    before = entries(app)
    client.get('/api/cards', headers=bearer(claude))
    client.post('/api/cards', json={'title': ''}, headers=bearer(claude))        # 400
    client.put('/api/cards/999', json={'title': 'x'}, headers=bearer(claude))    # 404
    client.delete('/api/cards/1', headers=bearer(claude))                        # 403
    assert entries(app) == before


def test_log_write_failure_does_not_fail_the_request(app, tmp_path):
    blocker = tmp_path / 'not-a-dir'
    blocker.write_text('')
    app.config['ACTIVITY_LOG_PATH'] = blocker / 'activity.log'
    admin = admin_session(app)
    response = app.test_client(use_cookies=False).post('/api/cards', json={'title': 'Still saved'}, headers=bearer(admin))
    assert response.status_code == 201


def test_size_cap_keeps_two_files_under_limit(app, monkeypatch):
    monkeypatch.setattr(config, 'ACTIVITY_LOG_MAX_BYTES', 4000)
    path = app.config['ACTIVITY_LOG_PATH']
    rotated = path.with_name('activity.log.1')
    with app.test_request_context():
        for i in range(200):
            activity.record('test.entry', n=i, padding='x' * 50)
    assert path.stat().st_size <= 2000
    assert rotated.stat().st_size <= 2000
    # The newest entry is in the live file, and nothing is lost within the window.
    live = [json.loads(line) for line in path.read_text().splitlines()]
    old = [json.loads(line) for line in rotated.read_text().splitlines()]
    numbers = [e['n'] for e in old + live]
    assert numbers[-1] == 199
    assert numbers == list(range(numbers[0], 200))
    assert not path.with_name('activity.log.2').exists()


def _write_many(log_path, worker, count, cap):
    from flask import Flask
    config.ACTIVITY_LOG_MAX_BYTES = cap
    app = Flask(__name__)
    app.config['ACTIVITY_LOG_PATH'] = log_path
    with app.test_request_context():
        for i in range(count):
            activity.record('test.entry', worker=worker, n=i)


def test_concurrent_processes_do_not_corrupt_or_exceed_cap(tmp_path):
    log_path = tmp_path / 'activity.log'
    cap = 20000
    ctx = multiprocessing.get_context('fork')
    workers = [ctx.Process(target=_write_many, args=(log_path, w, 300, cap)) for w in range(4)]
    for p in workers:
        p.start()
    for p in workers:
        p.join(30)
        assert p.exitcode == 0
    files = [log_path, log_path.with_name('activity.log.1')]
    assert sum(f.stat().st_size for f in files) <= cap
    for f in files:
        for line in f.read_text().splitlines():
            json.loads(line)  # every line is a whole entry
    # Each process's surviving entries are in order, with none missing or duplicated.
    seen = {}
    for f in reversed(files):  # rotated copy holds the older entries
        for line in f.read_text().splitlines():
            e = json.loads(line)
            seen.setdefault(e['worker'], []).append(e['n'])
    for numbers in seen.values():
        assert numbers == list(range(numbers[0], numbers[0] + len(numbers)))
    # The very last write of every process survived.
    assert all(numbers[-1] == 299 for numbers in seen.values())


def test_activity_endpoint_is_admin_only_and_newest_first(app):
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    claude = make_ai(app, admin, 'claude')
    for title in ('first', 'second', 'third'):
        client.post('/api/cards', json={'title': title}, headers=bearer(claude))
    assert client.get('/api/activity', headers=bearer(claude)).status_code == 403
    response = client.get('/api/activity', headers=bearer(admin))
    assert response.status_code == 200
    assert [e.get('title') for e in response.json] == ['third', 'second', 'first', None]   # None: claude's account
    assert [e['title'] for e in client.get('/api/activity?limit=2', headers=bearer(admin)).json] == ['third', 'second']
    # Bad or out-of-range limits fall back to sane values.
    assert len(client.get('/api/activity?limit=abc', headers=bearer(admin)).json) == 4
    assert len(client.get('/api/activity?limit=0', headers=bearer(admin)).json) == 1


def test_activity_endpoint_with_no_log_yet(app):
    admin = admin_session(app)
    response = app.test_client(use_cookies=False).get('/api/activity', headers=bearer(admin))
    assert response.status_code == 200
    assert response.json == []


def test_recent_reads_across_rotation_and_skips_partial_lines(app, monkeypatch):
    monkeypatch.setattr(config, 'ACTIVITY_LOG_MAX_BYTES', 3000)
    path = app.config['ACTIVITY_LOG_PATH']
    with app.test_request_context():
        for i in range(60):
            activity.record('test.entry', n=i, padding='y' * 20)
        assert path.with_name('activity.log.1').exists()
        with open(path, 'a') as handle:
            handle.write('{"half-written')  # a line still being written
        got = [e['n'] for e in activity.recent(1000)]
    assert got[0] == 59
    assert got == list(range(59, 59 - len(got), -1))
    live_count = sum(1 for line in path.read_text().splitlines() if line.endswith('}'))
    assert live_count < len(got)  # older entries came from the rotated file


def test_lines_backwards_handles_chunk_boundaries(tmp_path):
    path = tmp_path / 'lines.txt'
    lines = ['line-%03d-' % i + 'z' * (i % 13) for i in range(200)]
    path.write_text('\n'.join(lines) + '\n')
    for chunk in (1, 7, 64, 100000):
        assert list(activity._lines_backwards(path, chunk)) == list(reversed(lines))
