"""Shared by the phone notification tests: browsers, real subscription keys, a fake push service."""

import base64
import json
import os
from datetime import datetime, timedelta, timezone

import http_ece
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from homebase import config, database
from homebase.features import push, push_endpoints

CONTACT = 'mailto:admin@homebase-tests.org'
PASSWORD = 'a-secure-password'


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


class Phone:
    """A browser's push subscription, with the private half so tests can read what was sent."""

    def __init__(self, name):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = os.urandom(16)
        self.endpoint = f'https://web.push.apple.com/3/device/{name}-{os.urandom(4).hex()}'

    def subscription(self, **extra):
        public = self.key.public_key().public_bytes(serialization.Encoding.X962,
                                                    serialization.PublicFormat.UncompressedPoint)
        return {'endpoint': self.endpoint, 'keys': {'p256dh': b64(public), 'auth': b64(self.auth)}, **extra}

    def read(self, body: bytes) -> dict:
        return json.loads(http_ece.decrypt(body, private_key=self.key, auth_secret=self.auth, version='aes128gcm'))


class FakePushService:
    """Stands in for push_endpoints.post. `answers[endpoint]` is a list of SendResults (the last repeats)."""

    def __init__(self):
        self.sent = []          # (endpoint, body, headers)
        self.answers = {}
        self.watch_conn = None  # if set, every send asserts it has no open transaction

    def __call__(self, endpoint, body, headers):
        if self.watch_conn is not None:
            assert not self.watch_conn.in_transaction, 'a transaction was open during a network request'
        self.sent.append((endpoint, body, headers))
        queue = self.answers.get(endpoint) or [push_endpoints.SendResult(201)]
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def to(self, phone):
        return [phone.read(body) for endpoint, body, _ in self.sent if endpoint == phone.endpoint]


def browser(app, username, password=PASSWORD):
    """A test client signed in with a password, cookies kept, CSRF header on every request."""
    client = app.test_client()
    token = client.get('/api/auth/csrf').json['csrf_token']
    login = client.post('/api/auth/login', json={'username': username, 'password': password},
                        headers={'X-CSRF-Token': token})
    assert login.status_code == 200, login.json
    client.environ_base['HTTP_X_CSRF_TOKEN'] = login.json['csrf_token']
    return client


def ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).strftime('%Y-%m-%dT%H:%M:%SZ')


@pytest.fixture
def push_on(monkeypatch):
    monkeypatch.setattr(config, 'PUSH_CONTACT', CONTACT)
    monkeypatch.setattr(config, 'PUSH_ENABLED', True)
    fake = FakePushService()
    monkeypatch.setattr(push_endpoints, 'post', fake)
    return fake


@pytest.fixture
def people(app, push_on):
    """Browsers for admin, alice and bob, and their user ids."""
    admin = browser(app, 'admin', 'password-12345')
    ids = {'admin': 1}
    for name in ('alice', 'bob'):
        created = admin.post('/api/users', json={'username': name, 'password': PASSWORD, 'role': 'user'})
        assert created.status_code == 201, created.json
        ids[name] = created.json['id']
    return {'admin': admin, 'alice': browser(app, 'alice'), 'bob': browser(app, 'bob'), 'ids': ids}


@pytest.fixture
def conn(app):
    connection = database.connect(app.config['DATABASE_PATH'])
    yield connection
    connection.close()


def tick(conn, app):
    """One round of the background worker's push work (without its due-reminder step)."""
    with app.app_context():
        push.queue(conn)
        push.housekeeping(conn)
        return push.send_pending(conn, push_dir=app.config['PUSH_DIR'])


def device_log(app):
    """The Activity log's phone notification lines, oldest first."""
    path = app.config['ACTIVITY_LOG_PATH']
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as handle:
        entries = [json.loads(line) for line in handle if line.strip()]
    return [e for e in entries if e['action'].startswith('push.')]


def card_for(client, **fields):
    response = client.post('/api/cards', json={'title': 'Fix the gate', **fields})
    assert response.status_code == 201, response.json
    return response.json
