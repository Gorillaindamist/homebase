"""Update now: who may ask, when it's refused, progress, and the log entries."""
import json
import os
import time
from datetime import datetime, timedelta, timezone

import pytest

from helpers import NO_CSRF, bearer, key_for, sign_in
from homebase import config
from homebase.features import activity
from homebase.system import updates

PASSWORD = 'password-12345'


@pytest.fixture
def app(make_app, tmp_path):
    """Update now turned on, a helper that says it's idle, and a second administrator."""
    for name in ('request', 'status'):
        (tmp_path / 'update' / name).mkdir(parents=True)
    app = make_app(UI_UPDATES=True, UPDATE_DIR=tmp_path / 'update')
    assert sign_in(app).post('/api/users', json={
        'username': 'second', 'password': PASSWORD, 'role': 'admin'}).status_code == 201
    host_says(state='idle')
    return app


def host_says(**status):
    (config.UPDATE_DIR / 'status/status.json').write_text(json.dumps(status))


def ago(seconds):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime('%Y-%m-%dT%H:%M:%SZ')


def requested():
    return config.UPDATE_DIR / 'request/requested'


def log(app, action):
    with app.app_context():
        return [e for e in activity.recent(100) if e['action'] == action]


def test_only_a_signed_in_admin_may_ask(app):
    client = sign_in(app)
    client.post('/api/users', json={'username': 'worker', 'password': PASSWORD, 'role': 'user'})
    worker = sign_in(app, 'worker', PASSWORD)
    key = bearer(key_for(app, 'admin'))

    assert app.test_client().get('/api/status/update').status_code == 401
    assert app.test_client().post('/api/status/update').status_code == 403  # no CSRF token
    assert client.post('/api/status/update', headers=NO_CSRF).status_code == 403  # no CSRF token
    assert worker.get('/api/status/update').status_code == 403
    assert worker.post('/api/status/update').status_code == 403
    refused = app.test_client().post('/api/status/update', headers=key)
    assert refused.status_code == 403 and 'API keys' in refused.json['error']
    assert app.test_client().get('/api/status/update', headers=key).status_code == 403
    assert not requested().exists()


def test_refused_when_off_or_not_set_up(app, monkeypatch):
    client = sign_in(app)
    (config.UPDATE_DIR / 'status/status.json').unlink()
    assert client.get('/api/status/update').json == {'state': 'no_helper'}
    assert client.post('/api/status/update').status_code == 409
    host_says(state='idle')
    monkeypatch.setattr(config, 'UI_UPDATES', False)
    assert client.get('/api/status/update').json == {'state': 'off'}
    assert client.post('/api/status/update').status_code == 409
    assert not requested().exists()


def test_request_is_empty_and_only_one_wins(app):
    client = sign_in(app)
    answer = client.post('/api/status/update', json={'branch': 'evil'})
    assert (answer.status_code, answer.json) == (202, {'state': 'requested'})
    assert requested().read_bytes() == b''
    other = sign_in(app, 'second', PASSWORD)
    assert other.post('/api/status/update').status_code == 409
    assert [e['user'] for e in log(app, 'update.request')] == ['admin']


def test_refused_while_running_until_it_has_stalled(app):
    client = sign_in(app)
    host_says(state='running', step='building', started_at=ago(60))
    assert client.get('/api/status/update').json['step'] == 'building'
    assert client.post('/api/status/update').status_code == 409
    host_says(state='running', step='building', started_at=ago(updates.STALLED_SECONDS + 60))
    assert client.get('/api/status/update').json['state'] == 'failed'
    assert client.post('/api/status/update').status_code == 202


def test_previous_result_is_not_mistaken_for_the_new_one(app):
    client = sign_in(app)
    host_says(state='succeeded', started_at=ago(900), finished_at=ago(800))
    client.post('/api/status/update')
    requested().unlink()        # the host has taken it, but hasn't reported yet
    assert client.get('/api/status/update').json == {'state': 'requested'}
    host_says(state='succeeded', started_at=ago(1), finished_at=ago(0))
    assert client.get('/api/status/update').json['state'] == 'succeeded'


def test_silent_helper_can_be_asked_again(app, monkeypatch):
    client = sign_in(app)
    client.post('/api/status/update')
    later = time.time() + updates.PICKUP_SECONDS + 1
    monkeypatch.setattr(updates.time, 'time', lambda: later)
    assert client.get('/api/status/update').json == {'state': 'not_responding'}
    assert client.post('/api/status/update').status_code == 202
    assert requested().exists()


@pytest.mark.skipif(os.geteuid() == 0, reason='root ignores folder permissions')
def test_unwritable_folder_is_explained(app):
    client = sign_in(app)
    requested().parent.chmod(0o555)
    try:
        answer = client.post('/api/status/update')
    finally:
        requested().parent.chmod(0o755)
    assert answer.status_code == 409 and 'write' in answer.json['error']
    assert log(app, 'update.request') == []


def test_outcome_logged_once_under_the_requester(app):
    client = sign_in(app)
    client.post('/api/status/update')
    host_says(state='rolled_back', started_at=ago(5), finished_at=ago(1), message='Put back.')
    other = sign_in(app, 'second', PASSWORD)
    for path in ('/api/status', '/api/status/update', '/api/status'):
        assert other.get(path).status_code == 200
    entries = log(app, 'update.finish')
    assert [(e['user'], e['via'], e['name'], e['message']) for e in entries] == [
        ('admin', 'update-helper', 'rolled_back', 'Put back.')]


def test_a_run_started_by_hand_has_no_user(app):
    client = sign_in(app)
    host_says(state='succeeded', started_at=ago(5), finished_at=ago(1))
    client.get('/api/status')
    assert [e['user'] for e in log(app, 'update.finish')] == [None]


def test_outcome_logged_once_even_if_the_next_request_is_refused(app):
    """A refusal must not lose the note that the outcome was logged."""
    client = sign_in(app)
    host_says(state='succeeded', started_at=ago(5), finished_at=ago(1))
    requested().touch()        # e.g. made by hand, so the new request is refused
    for _ in range(2):
        assert client.post('/api/status/update').status_code == 409
    assert len(log(app, 'update.finish')) == 1
