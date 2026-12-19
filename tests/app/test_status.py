"""Server status: counts, sizes, the installed commit, and the update check."""
import io
import json
import urllib.error

import pytest

from helpers import admin_session
from homebase import config, database
from homebase.system import status, version
from push_helpers import ago

SHA = 'a' * 40


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError('tests must not use the network')
    monkeypatch.setattr(status.urllib.request, 'urlopen', refuse)


@pytest.fixture
def app(make_app):
    app = make_app(UPDATE_REPO='someone/homebase')
    app.config['INSTALLED_COMMIT'] = {'sha': SHA, 'modified': False}
    return app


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


def test_empty_board(app):
    data = app.test_client(use_cookies=False).get('/api/status', headers=admin_session(app)).json
    assert data['cards'] == {'created': 0, 'active': 0, 'by_status': {'todo': 0, 'in_progress': 0, 'done': 0},
                             'archived': 0, 'trash': 0, 'purged': 0}
    assert data['database_bytes'] > 0
    assert data['app_uptime_seconds'] >= 0
    assert data['commit'] == {'sha': SHA, 'modified': False}
    assert data['version'] == version.release_version(config.BASE_DIR) and data['version']
    services = data['services']
    assert {key: services[key] for key in ('devices', 'pending', 'failed_24h', 'last_backup')} == {
        'devices': 0, 'pending': 0, 'failed_24h': 0, 'last_backup': None}
    assert services['push_enabled'] is (services['push_off_reason'] is None)


def test_services_count_devices_queue_and_recent_failures(app, tmp_path):
    conn = database.connect(tmp_path / 'test.db')
    with conn:
        conn.execute("INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, created_at) "
                     "VALUES (1, 'https://push.test/1', 'k', 'a', ?)", (ago(),))
        for _ in range(5):
            conn.execute("INSERT INTO notifications (user_id, kind, created_at) VALUES (1, 'test', ?)", (ago(),))
        for n, (state, when) in enumerate([('pending', ago()), ('sending', ago()), ('sent', ago()),
                                           ('failed', ago(hours=2)), ('expired', ago(days=2))], start=1):
            conn.execute("INSERT INTO push_deliveries (notification_id, subscription_id, status, next_attempt_at, "
                         "created_at, updated_at) VALUES (?, 1, ?, ?, ?, ?)", (n, state, when, when, when))
    conn.close()
    (tmp_path / status.BACKUP_MARKER).write_text('2026-12-04T03:15:00Z\n')
    services = app.test_client(use_cookies=False).get('/api/status', headers=admin_session(app)).json['services']
    assert (services['devices'], services['pending'], services['failed_24h']) == (1, 2, 1)
    assert services['last_backup'] == '2026-12-04T03:15:00Z'


def test_release_version_is_the_newest_changelog_heading(tmp_path):
    assert version.release_version(tmp_path) is None
    (tmp_path / 'CHANGELOG.md').write_text('# Changelog\n\n## Unreleased\n\n## 2.3.4 (2027-01-01)\n\n## 2.3.3\n')
    assert version.release_version(tmp_path) == '2.3.4'


def test_counts_follow_cards_through_archive_trash_and_purge(app):
    client, admin = app.test_client(use_cookies=False), admin_session(app)
    ids = [client.post('/api/cards', headers=admin, json={'title': 'x', 'status': s}).json['id']
           for s in ('todo', 'in_progress', 'done', 'done', 'done')]
    assert client.post(f'/api/cards/{ids[2]}/archive', headers=admin).status_code == 200
    for card_id in ids[3:]:
        assert client.delete(f'/api/cards/{card_id}', headers=admin).status_code == 204
    # Purge the newest card: the all-time count must not drop with it.
    assert client.delete(f'/api/trash/{ids[4]}', headers=admin).status_code == 204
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


def test_warnings():
    good = {'disk': {'total_bytes': 10 * 1024 ** 3, 'free_bytes': 5 * 1024 ** 3},
            'services': {'last_backup': ago(hours=3), 'push_enabled': True, 'pending': 0}}
    assert status.warnings(good, {'expires_soon': False}) == []
    assert status.warnings(good, None) == []
    bad = {'disk': {'total_bytes': 10 * 1024 ** 3, 'free_bytes': 1024 ** 3},
           'services': {'last_backup': ago(days=3), 'push_enabled': True, 'pending': 25}}
    assert status.warnings(bad, {'expires_soon': True}) == [
        'The disk is nearly full', 'The last backup is more than two days old',
        'The HTTPS certificate expires soon', 'Phone notifications are piling up']
    never = {'disk': None, 'services': {'last_backup': None, 'push_enabled': False, 'pending': 0}}
    assert status.warnings(never, None) == ['No backup has been made yet', 'Phone notifications are off']


def test_status_has_disk_and_warnings(app):
    data = app.test_client(use_cookies=False).get('/api/status', headers=admin_session(app)).json
    assert data['disk']['free_bytes'] <= data['disk']['total_bytes']
    assert data['disk']['photos_bytes'] == 0 < data['disk']['homebase_bytes']   # the database, at least
    assert 'No backup has been made yet' in data['warnings']
