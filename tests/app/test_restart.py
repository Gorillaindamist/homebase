"""Restart app: who may, when it's refused, and what it does."""
import signal

import pytest

from homebase import config, database
from homebase.app import create_app
from homebase.features import activity
from homebase.features.api_keys import create_api_key
from homebase.system import restart, updates

PASSWORD = 'password-12345'


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    monkeypatch.setattr(config, 'UI_UPDATES', False)
    app = create_app(tmp_path / 'test.db')
    app.config['TESTING'] = True
    result = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input=f'{PASSWORD}\n{PASSWORD}\n')
    assert result.exit_code == 0, result.output
    return app


@pytest.fixture(autouse=True)
def kills(monkeypatch):
    """Never signal anything for real; returns what would have been sent."""
    sent = []
    monkeypatch.setattr(restart.os, 'kill', lambda pid, sig: sent.append((pid, sig)))
    return sent


@pytest.fixture
def in_docker(monkeypatch):
    monkeypatch.setattr(restart, 'supported', lambda: True)


def sign_in(app, username='admin'):
    client = app.test_client()
    token = client.get('/api/auth/csrf').json['csrf_token']
    answer = client.post('/api/auth/login', headers={'X-CSRF-Token': token},
                         json={'username': username, 'password': PASSWORD})
    assert answer.status_code == 200
    return client, {'X-CSRF-Token': answer.json['csrf_token']}


def test_restarts_and_logs_it(app, kills, in_docker):
    client, headers = sign_in(app)
    assert client.post('/api/status/restart', headers=headers).status_code == 202
    assert kills == [(1, signal.SIGTERM)]
    with app.app_context():
        assert [(e['user'], e['via']) for e in activity.recent(10) if e['action'] == 'app.restart'] == [('admin', 'browser')]


def test_only_a_signed_in_admin_may(app, kills, in_docker):
    client, headers = sign_in(app)
    client.post('/api/users', headers=headers, json={'username': 'worker', 'password': PASSWORD, 'role': 'user'})
    worker, worker_headers = sign_in(app, 'worker')
    conn = database.connect(app.config['DATABASE_PATH'])
    admin_id = conn.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()['id']
    key = {'Authorization': 'Bearer ' + create_api_key(conn, admin_id, 'admin')[0]}
    conn.close()
    assert client.post('/api/status/restart').status_code == 403                 # no CSRF token
    assert worker.post('/api/status/restart', headers=worker_headers).status_code == 403
    assert app.test_client().post('/api/status/restart', headers=key).status_code == 403
    assert kills == []


def test_refused_outside_docker(app, kills):
    """The test run is not a gunicorn worker, so this is the real check."""
    client, headers = sign_in(app)
    assert client.post('/api/status/restart', headers=headers).status_code == 409
    assert kills == []


@pytest.mark.parametrize('state', ['requested', 'running'])
def test_refused_during_an_update(app, kills, in_docker, monkeypatch, state):
    client, headers = sign_in(app)
    monkeypatch.setattr(updates, 'current', lambda: {'state': state})
    answer = client.post('/api/status/restart', headers=headers)
    assert answer.status_code == 409 and 'update' in answer.json['error']
    assert kills == []


def test_status_says_whether_it_can_and_which_run_this_is(app, monkeypatch):
    client, _ = sign_in(app)
    first = client.get('/api/status').json
    assert first['can_restart'] is False
    assert first['app_instance'] == client.get('/api/status').json['app_instance'] is not None
    monkeypatch.setattr(restart, 'supported', lambda: True)
    assert client.get('/api/status').json['can_restart'] is True
