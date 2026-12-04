"""Restart app: who may, when it's refused, and what it does."""
import signal

import pytest

from helpers import NO_CSRF, bearer, key_for, sign_in
from homebase.features import activity
from homebase.system import restart, updates

PASSWORD = 'password-12345'


@pytest.fixture
def app(make_app):
    return make_app(UI_UPDATES=False)


@pytest.fixture(autouse=True)
def kills(monkeypatch):
    """Never signal anything for real; returns what would have been sent."""
    sent = []
    monkeypatch.setattr(restart.os, 'kill', lambda pid, sig: sent.append((pid, sig)))
    return sent


@pytest.fixture
def in_docker(monkeypatch):
    monkeypatch.setattr(restart, 'supported', lambda: True)


def test_restarts_and_logs_it(app, kills, in_docker):
    client = sign_in(app)
    assert client.post('/api/status/restart').status_code == 202
    assert kills == [(1, signal.SIGTERM)]
    with app.app_context():
        assert [(e['user'], e['via']) for e in activity.recent(10) if e['action'] == 'app.restart'] == [('admin', 'browser')]


def test_only_a_signed_in_admin_may(app, kills, in_docker):
    client = sign_in(app)
    client.post('/api/users', json={'username': 'worker', 'password': PASSWORD, 'role': 'user'})
    worker = sign_in(app, 'worker', PASSWORD)
    key = bearer(key_for(app, 'admin'))
    assert client.post('/api/status/restart', headers=NO_CSRF).status_code == 403  # no CSRF token
    assert worker.post('/api/status/restart').status_code == 403
    assert app.test_client().post('/api/status/restart', headers=key).status_code == 403
    assert kills == []


def test_refused_outside_docker(app, kills):
    """The test run is not a gunicorn worker, so this is the real check."""
    client = sign_in(app)
    assert client.post('/api/status/restart').status_code == 409
    assert kills == []


@pytest.mark.parametrize('state', ['requested', 'running'])
def test_refused_during_an_update(app, kills, in_docker, monkeypatch, state):
    client = sign_in(app)
    monkeypatch.setattr(updates, 'current', lambda: {'state': state})
    answer = client.post('/api/status/restart')
    assert answer.status_code == 409 and 'update' in answer.json['error']
    assert kills == []


def test_status_says_whether_it_can_and_which_run_this_is(app, monkeypatch):
    client = sign_in(app)
    first = client.get('/api/status').json
    assert first['can_restart'] is False
    assert first['app_instance'] == client.get('/api/status').json['app_instance'] is not None
    monkeypatch.setattr(restart, 'supported', lambda: True)
    assert client.get('/api/status').json['can_restart'] is True
