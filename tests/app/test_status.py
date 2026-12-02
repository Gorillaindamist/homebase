"""Server status: counts, sizes, the installed commit, and the update check."""
import io
import json
import urllib.error

import pytest

from helpers import admin_session
from homebase import config, database
from homebase.app import create_app
from homebase.features.api_keys import create_api_key
from homebase.system import status

SHA = 'a' * 40


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError('tests must not use the network')
    monkeypatch.setattr(status.urllib.request, 'urlopen', refuse)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    monkeypatch.setattr(config, 'UPDATE_REPO', 'someone/homebase')
    app = create_app(tmp_path / 'test.db')
    app.config['TESTING'] = True
    app.config['INSTALLED_COMMIT'] = {'sha': SHA, 'modified': False}
    result = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
    assert result.exit_code == 0, result.output
    return app


def key_for(app, username):
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        user = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        return {'Authorization': 'Bearer ' + create_api_key(conn, user['id'], username)[0]}
    finally:
        conn.close()


def github_says(monkeypatch, answer):
    """Stub GitHub with a JSON body or an exception; returns the URLs asked for."""
    asked = []

    def urlopen(request, timeout):
        asked.append(request.full_url)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())
    monkeypatch.setattr(status.urllib.request, 'urlopen', urlopen)
    return asked


def http_error(code):
    return urllib.error.HTTPError('https://api.github.com', code, 'x', {}, None)


def test_status_is_admin_only(app):
    client, admin = app.test_client(use_cookies=False), admin_session(app)
    client.post('/api/users', headers=admin,
                json={'username': 'worker', 'password': 'a-secure-password', 'role': 'user'})
    worker = key_for(app, 'worker')
    assert client.get('/api/status').status_code == 401
    assert client.get('/api/status', headers=worker).status_code == 403
    assert client.post('/api/status/check-update', headers=worker).status_code == 403


def test_empty_board(app):
    data = app.test_client(use_cookies=False).get('/api/status', headers=admin_session(app)).json
    assert data['cards'] == {'created': 0, 'active': 0, 'by_status': {'todo': 0, 'in_progress': 0, 'done': 0},
                             'archived': 0, 'trash': 0, 'purged': 0}
    assert data['database_bytes'] > 0
    assert data['app_uptime_seconds'] >= 0
    assert data['commit'] == {'sha': SHA, 'modified': False}


def test_counts_follow_cards_through_archive_trash_and_purge(app):
    client, admin = app.test_client(use_cookies=False), admin_session(app)
    ids = [client.post('/api/cards', headers=admin, json={'title': 'x', 'status': s}).json['id']
           for s in ('todo', 'in_progress', 'done', 'done', 'done')]
    assert client.post(f'/api/cards/{ids[2]}/archive', headers=admin).status_code == 200
    for card_id in ids[3:]:
        assert client.delete(f'/api/cards/{card_id}', headers=admin).status_code == 204
    # Purge the newest card: the all-time count must not drop with it.
    assert client.delete(f'/api/trash/{ids[4]}', headers=admin).status_code in (200, 204)
    assert client.get('/api/status', headers=admin).json['cards'] == {
        'created': 5, 'active': 2, 'by_status': {'todo': 1, 'in_progress': 1, 'done': 0},
        'archived': 1, 'trash': 1, 'purged': 1}


def test_installed_commit_sources(tmp_path):
    assert status.installed_commit(tmp_path) is None
    (tmp_path / 'COMMIT').write_text(SHA + '-dirty\n')
    assert status.installed_commit(tmp_path) == {'sha': SHA, 'modified': True}
    # Git's own answer wins over a COMMIT file left behind.
    git = tmp_path / '.git'
    (git / 'refs/heads/f').mkdir(parents=True)
    (git / 'HEAD').write_text('ref: refs/heads/f/x\n')
    (git / 'packed-refs').write_text(f'# pack-refs\n{"b" * 40} refs/heads/f/x\n')
    assert status.installed_commit(tmp_path)['sha'] == 'b' * 40
    (git / 'refs/heads/f/x').write_text('c' * 40 + '\n')
    assert status.installed_commit(tmp_path)['sha'] == 'c' * 40
    (git / 'HEAD').write_text('d' * 40 + '\n')      # a checked-out tag
    assert status.installed_commit(tmp_path)['sha'] == 'd' * 40


@pytest.mark.parametrize('ahead, behind, state', [(0, 0, 'current'), (0, 2, 'current'), (3, 0, 'behind'), (3, 1, 'behind')])
def test_update_check_compares_with_main(app, monkeypatch, ahead, behind, state):
    asked = github_says(monkeypatch, {'ahead_by': ahead, 'behind_by': behind})
    data = app.test_client(use_cookies=False).post('/api/status/check-update', headers=admin_session(app)).json
    assert (data['state'], data['missing_commits'], data['extra_commits']) == (state, ahead, behind)
    assert asked == [f'https://api.github.com/repos/someone/homebase/compare/{SHA}...main?per_page=1&page=2']


def test_update_check_without_an_answer(app, monkeypatch):
    client, admin = app.test_client(use_cookies=False), admin_session(app)

    def check():
        return client.post('/api/status/check-update', headers=admin)

    github_says(monkeypatch, http_error(404))
    assert check().json['state'] == 'unpublished'
    for problem, text in ((http_error(403), 'limiting'), (http_error(500), '500'),
                          (urllib.error.URLError('down'), 'reach GitHub'), (TimeoutError(), 'reach GitHub')):
        github_says(monkeypatch, problem)
        response = check()
        assert response.status_code == 502 and text in response.json['error']

    # Neither of these may contact GitHub.
    asked = github_says(monkeypatch, {})
    app.config['INSTALLED_COMMIT'] = None
    assert check().json['state'] == 'unknown'
    monkeypatch.setattr(config, 'UPDATE_REPO', '')
    assert check().json == {'state': 'disabled'}
    assert asked == []
