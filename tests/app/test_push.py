"""Phone notifications: the API, devices, sign-out and accounts, the Home Screen app files."""

import json
from pathlib import Path

import pytest

from helpers import key_for
from homebase import config, database
from homebase.app import safe_next
from homebase.features import push, push_endpoints
from push_helpers import (Phone, ago, browser, card_for, conn, device_log, people, push_on, tick)  # noqa: F401


def subscribe(client, phone, **extra):
    return client.post('/api/push/subscribe', json=phone.subscription(**extra))


def device_rows(conn, user_id=None):
    sql = 'SELECT * FROM push_subscriptions' + (' WHERE user_id = ?' if user_id else '') + ' ORDER BY id'
    return conn.execute(sql, (user_id,) if user_id else ()).fetchall()


# ---------------------------------------------------------- Home Screen app files

def test_manifest_and_service_worker_load_without_signing_in(app):
    client = app.test_client()
    manifest = client.get('/manifest.webmanifest')
    assert manifest.status_code == 200
    assert manifest.mimetype == 'application/manifest+json'
    data = json.loads(manifest.data)
    assert (data['id'], data['scope'], data['start_url'], data['display']) == ('/', '/', '/', 'standalone')
    assert {icon['sizes'] for icon in data['icons']} == {'192x192', '512x512'}
    for icon in data['icons']:
        assert client.get(icon['src']).status_code == 200
    worker = client.get('/sw.js')
    assert worker.status_code == 200 and b'showNotification' in worker.data
    assert worker.headers['Service-Worker-Allowed'] == '/'
    assert worker.headers['Cache-Control'] == 'no-cache'
    assert 'javascript' in worker.mimetype


def test_pages_link_the_manifest_and_apple_icon(app):
    client = app.test_client()
    login = client.get('/login').data.decode()
    assert 'rel="manifest"' in login and 'apple-touch-icon' in login and 'apple-mobile-web-app-capable' in login
    assert client.get('/static/Bold_Blue_HB_App_Icon_180x180.png?v=2').status_code == 200


def test_a_tapped_notification_survives_signing_in(app):
    client = app.test_client()
    response = client.get('/?notification=42')
    assert response.status_code == 302
    assert response.headers['Location'] == '/login?next=/?notification%3D42'
    assert client.get('/').headers['Location'] == '/login'   # plain visits stay plain
    signed_in = browser(app, 'admin', 'password-12345')
    assert signed_in.get('/login?next=/?notification%3D42').headers['Location'] == '/?notification=42'
    assert signed_in.get('/login?next=//evil.example/').headers['Location'] == '/'


@pytest.mark.parametrize('target, expected', [
    ('/?notification=5', '/?notification=5'), ('/#home', '/#home'), (None, '/'), ('', '/'),
    ('https://evil.example/', '/'), ('//evil.example', '/'), ('/\\evil.example', '/'), ('javascript:alert(1)', '/'),
    ('/\r\nSet-Cookie: x', '/'), ('/' + 'a' * 400, '/')])
def test_safe_next(target, expected):
    assert safe_next(target) == expected


# ------------------------------------------------------------------- config

def test_off_without_a_contact(app, monkeypatch):
    monkeypatch.setattr(config, 'PUSH_CONTACT', '')
    alice = browser(app, 'admin', 'password-12345')
    data = alice.get('/api/push/config').json
    assert data['enabled'] is False and 'PUSH_CONTACT' in data['reason'] and data['public_key'] is None
    assert subscribe(alice, Phone('a')).status_code == 409
    assert alice.post('/api/push/test').status_code == 409


@pytest.mark.parametrize('contact', ['me@home.org', 'mailto:me@localhost', 'https://homebase.local',
                                     'mailto:admin@example.com', 'http://myhome.org',
                                     'https://github.com/owner/repo', 'https://myhome.org/'])
def test_contacts_push_services_refuse_are_refused(app, monkeypatch, contact):
    monkeypatch.setattr(config, 'PUSH_CONTACT', contact)
    data = browser(app, 'admin', 'password-12345').get('/api/push/config').json
    assert data['enabled'] is False and 'PUSH_CONTACT' in data['reason']


def test_push_enabled_false_turns_it_off(app, push_on, monkeypatch):
    monkeypatch.setattr(config, 'PUSH_ENABLED', False)
    data = browser(app, 'admin', 'password-12345').get('/api/push/config').json
    assert data['enabled'] is False and 'PUSH_ENABLED' in data['reason']


def test_config_gives_the_public_key(app, people):
    data = people['alice'].get('/api/push/config').json
    assert data['enabled'] is True and data['reason'] is None
    assert len(data['public_key']) == 87   # 65 bytes, base64url without padding


def test_api_keys_are_refused(app, people):
    client = app.test_client(use_cookies=False)
    headers = {'Authorization': f"Bearer {key_for(app, 'alice')}"}
    assert client.get('/api/push/config', headers=headers).status_code == 403
    assert client.get('/api/push/devices', headers=headers).status_code == 403
    response = client.post('/api/push/subscribe', json=Phone('a').subscription(), headers=headers)
    assert response.status_code == 403
    assert client.post('/api/push/test', headers=headers).status_code == 403


def test_signed_out_is_401(app, push_on):
    client = app.test_client()
    assert client.get('/api/push/devices').status_code == 401


# ------------------------------------------------------------------ devices

def test_subscribe_list_rename_hide_delete(app, people, conn):
    alice, phone = people['alice'], Phone('alice')
    created = subscribe(alice, phone, label='Alice’s iPhone')
    assert created.status_code == 201
    device = created.json
    assert device['label'] == 'Alice’s iPhone' and device['hide_content'] is False
    assert 'endpoint' not in device
    listed = alice.get('/api/push/devices').json
    assert listed['current'] == device['id'] and [d['id'] for d in listed['devices']] == [device['id']]
    assert 'endpoint' not in json.dumps(listed)

    again = subscribe(alice, phone)   # the same browser again (reconcile): same device, label kept
    assert again.status_code == 201 and again.json['id'] == device['id'] and again.json['label'] == 'Alice’s iPhone'
    assert len(device_rows(conn)) == 1

    renamed = alice.patch(f"/api/push/devices/{device['id']}", json={'label': 'Kitchen iPad', 'hide_content': True})
    assert renamed.status_code == 200 and renamed.json['label'] == 'Kitchen iPad' and renamed.json['hide_content']
    assert alice.patch(f"/api/push/devices/{device['id']}", json={'endpoint': 'x'}).status_code == 400
    assert alice.patch(f"/api/push/devices/{device['id']}", json={'hide_content': 'yes'}).status_code == 400

    assert alice.delete(f"/api/push/devices/{device['id']}").status_code == 204
    assert alice.get('/api/push/devices').json == {'devices': [], 'current': None}
    assert alice.delete(f"/api/push/devices/{device['id']}").status_code == 404


@pytest.mark.parametrize('change', [
    {'keys': {'p256dh': 'short', 'auth': 'AAAAAAAAAAAAAAAAAAAAAA'}},
    {'keys': {'auth': 'AAAAAAAAAAAAAAAAAAAAAA'}},
    {'keys': 'nope'},
    {'label': 'x' * 61},
    {'hide_content': 'yes'},
])
def test_bad_subscriptions_are_refused(app, people, change):
    body = {**Phone('a').subscription(), **change}
    assert people['alice'].post('/api/push/subscribe', json=body).status_code == 400


def test_others_devices_look_like_they_dont_exist(app, people):
    alice, bob = people['alice'], people['bob']
    device = subscribe(alice, Phone('alice')).json
    assert bob.get('/api/push/devices').json['devices'] == []
    assert bob.patch(f"/api/push/devices/{device['id']}", json={'label': 'mine now'}).status_code == 404
    assert bob.delete(f"/api/push/devices/{device['id']}").status_code == 404
    assert bob.post('/api/push/test').status_code == 409   # bob has no device in his session
    assert alice.get('/api/push/devices').json['devices'][0]['label'] == 'Device'


def test_writes_need_the_csrf_token(app, people):
    alice = people['alice']
    device = subscribe(alice, Phone('alice')).json
    alice.environ_base.pop('HTTP_X_CSRF_TOKEN')
    assert subscribe(alice, Phone('other')).status_code == 403
    assert alice.patch(f"/api/push/devices/{device['id']}", json={'label': 'x'}).status_code == 403
    assert alice.delete(f"/api/push/devices/{device['id']}").status_code == 403
    assert alice.post('/api/push/test').status_code == 403
    assert len(alice.get('/api/push/devices').json['devices']) == 1


def test_device_changes_are_rate_limited(app, people):
    alice = people['alice']
    for n in range(push.LIMIT_CHANGES[0]):
        assert subscribe(alice, Phone(f'p{n % 3}')).status_code == 201
    limited = subscribe(alice, Phone('one-more'))
    assert limited.status_code == 429 and int(limited.headers['Retry-After']) > 0
    assert people['bob'].post('/api/push/subscribe', json=Phone('b').subscription()).status_code == 201


def test_tests_are_rate_limited(app, people):
    alice = people['alice']
    subscribe(alice, Phone('alice'))
    for _ in range(push.LIMIT_TEST[0]):
        assert alice.post('/api/push/test').status_code == 200
    assert alice.post('/api/push/test').status_code == 429


def test_test_goes_only_to_the_device_asking(app, people, push_on):
    phone, laptop = Phone('phone'), Phone('laptop')
    on_phone, on_laptop = browser(app, 'alice'), browser(app, 'alice')
    subscribe(on_phone, phone)
    subscribe(on_laptop, laptop)
    assert on_phone.post('/api/push/test').json == {'sent': True}
    assert [endpoint for endpoint, _, _ in push_on.sent] == [phone.endpoint]
    assert push_on.to(phone)[0]['body'].startswith('Test notification')


def test_a_failed_test_says_why_and_a_gone_device_is_removed(app, people, push_on, conn):
    alice, phone = people['alice'], Phone('alice')
    subscribe(alice, phone)
    push_on.answers[phone.endpoint] = [push_endpoints.SendResult(500, error='busy'),
                                       push_endpoints.SendResult(410)]
    failed = alice.post('/api/push/test')
    assert failed.status_code == 502 and '500' in failed.json['error']
    gone = alice.post('/api/push/test')
    assert gone.status_code == 502 and 'expired' in gone.json['error']
    assert device_rows(conn) == []


def test_a_signing_failure_is_reported_as_ours_and_sends_nothing(app, people, push_on, monkeypatch):
    from homebase.features import push_keys

    class Unsigned:
        def sign(self, claims):
            raise ValueError('Missing sub')
    monkeypatch.setattr(push_keys, 'load', lambda *_: Unsigned())
    alice = people['alice']
    subscribe(alice, Phone('alice'))
    response = alice.post('/api/push/test')
    assert response.status_code == 502
    assert response.json['error'].startswith("Homebase couldn't send it") and 'Missing sub' in response.json['error']
    assert push_on.sent == []


def test_too_many_devices(app, people, monkeypatch):
    monkeypatch.setattr(push, 'DEVICES_PER_USER', 2)
    alice = people['alice']
    assert subscribe(alice, Phone('a')).status_code == 201
    assert subscribe(alice, Phone('b')).status_code == 201
    assert subscribe(alice, Phone('c')).status_code == 400


# -------------------------------------------------- sign-out and account changes

def test_signing_out_removes_this_device_only(app, people, conn):
    on_phone, on_laptop = browser(app, 'alice'), browser(app, 'alice')
    phone = subscribe(on_phone, Phone('phone')).json
    laptop = subscribe(on_laptop, Phone('laptop')).json
    assert on_phone.post('/api/auth/logout').status_code == 204
    assert [row['id'] for row in device_rows(conn)] == [laptop['id']]
    assert phone['id'] != laptop['id']


def test_another_account_on_the_same_browser_takes_the_device(app, people, push_on, conn):
    alice, bob = people['alice'], people['bob']
    shared = Phone('shared')
    device = subscribe(alice, shared).json
    card = card_for(alice)
    bob.post(f"/api/cards/{card['id']}/comments", json={'body': 'done?'})   # alice hears about it
    push.queue(conn)
    assert conn.execute("SELECT COUNT(*) FROM push_deliveries WHERE status = 'pending'").fetchone()[0] == 1

    moved = subscribe(bob, shared)
    assert moved.status_code == 201 and moved.json['id'] == device['id']
    row = device_rows(conn)[0]
    assert row['user_id'] == people['ids']['bob'] and row['label'] == ''
    assert conn.execute('SELECT COUNT(*) FROM push_deliveries').fetchone()[0] == 0
    push.send_pending(conn, push_dir=app.config['PUSH_DIR'])
    assert push_on.sent == []   # alice's comment never reaches bob
    assert alice.get('/api/push/devices').json['devices'] == []


@pytest.mark.parametrize('change', [{'active': False}, {'password': 'another-password-1'}, {'role': 'admin'}])
def test_deactivation_and_password_reset_remove_all_their_devices(app, people, conn, change):
    subscribe(browser(app, 'alice'), Phone('one'))
    subscribe(browser(app, 'alice'), Phone('two'))
    bobs = subscribe(people['bob'], Phone('bob')).json
    response = people['admin'].patch(f"/api/users/{people['ids']['alice']}", json=change)
    assert response.status_code == 200, response.json
    assert [row['id'] for row in device_rows(conn)] == [bobs['id']]


def test_renaming_someone_keeps_their_devices(app, people, conn):
    subscribe(people['alice'], Phone('one'))
    people['admin'].patch(f"/api/users/{people['ids']['alice']}", json={'name': 'Alice A.'})
    assert len(device_rows(conn)) == 1


def test_inactive_users_get_nothing(app, people, push_on, conn):
    alice, bob = people['alice'], people['bob']
    phone = Phone('alice')
    subscribe(alice, phone)
    card = card_for(alice)
    bob.post(f"/api/cards/{card['id']}/comments", json={'body': 'hello'})
    push.queue(conn)
    # Deactivated straight in the database, so the device stays: the sender must still skip it.
    with database.transaction(conn):
        conn.execute('UPDATE users SET active = 0 WHERE id = ?', (people['ids']['alice'],))
    tick(conn, app)
    assert push_on.sent == []


# ------------------------------------------------------- the Activity log

def test_devices_starting_and_stopping_are_logged_once_each(app, people, push_on):
    phone, laptop = Phone('phone'), Phone('laptop')
    on_phone, on_laptop = browser(app, 'alice'), browser(app, 'alice')
    first = subscribe(on_phone, phone, label='iPhone').json
    subscribe(on_phone, phone)                         # reconcile: same browser again
    on_phone.patch(f"/api/push/devices/{first['id']}", json={'label': 'Kitchen'})   # renames aren't logged
    laptop_id = subscribe(on_laptop, laptop, label='Laptop').json['id']
    on_phone.delete(f"/api/push/devices/{laptop_id}")  # removed from another device's Profile
    on_phone.post('/api/auth/logout')
    log = device_log(app)
    assert [(e['action'], e['name'], e['user']) for e in log] == [
        ('push.device_add', 'iPhone of alice', 'alice'),
        ('push.device_add', 'Laptop of alice', 'alice'),
        ('push.device_remove', 'Laptop of alice (removed in Profile)', 'alice'),
        ('push.device_remove', 'Kitchen of alice (signed out)', 'alice'),
    ]
    assert all(e['target_user'] == 'alice' and isinstance(e['device_id'], int) for e in log)
    assert 'endpoint' not in json.dumps(log) and phone.endpoint not in json.dumps(log)


def test_turning_off_here_and_moving_to_another_account_are_logged(app, people):
    alice, bob, shared = people['alice'], people['bob'], Phone('shared')
    device = subscribe(alice, shared, label='Shared iPad').json
    subscribe(bob, shared, label='Shared iPad')
    bob.delete(f"/api/push/devices/{device['id']}")
    assert [e['name'] for e in device_log(app)] == [
        'Shared iPad of alice',
        'Shared iPad of bob (moved from alice: they signed in on this browser before)',
        'Shared iPad of bob (turned off on this device)',
    ]


@pytest.mark.parametrize('change, why', [({'active': False}, 'account deactivated'),
                                         ({'password': 'another-password-1'}, 'password changed'),
                                         ({'role': 'admin'}, 'role changed')])
def test_account_changes_are_logged(app, people, change, why):
    subscribe(people['alice'], Phone('one'), label='iPhone')
    people['admin'].patch(f"/api/users/{people['ids']['alice']}", json=change)
    last = device_log(app)[-1]
    assert (last['action'], last['name'], last['user']) == ('push.device_remove', f'iPhone of alice ({why})', 'admin')


def test_a_subscription_the_push_service_dropped_is_logged_by_the_worker(app, people, push_on, conn):
    phone = Phone('alice')
    subscribe(people['alice'], phone, label='iPhone')
    push_on.answers[phone.endpoint] = [push_endpoints.SendResult(410)]
    card = card_for(people['alice'])
    people['bob'].post(f"/api/cards/{card['id']}/comments", json={'body': 'hi'})
    tick(conn, app)
    last = device_log(app)[-1]
    assert (last['user'], last['via'], last['action']) == ('system', 'push-worker', 'push.device_remove')
    assert last['name'] == "iPhone of alice (the push service says this browser's subscription no longer exists (410))"


def test_the_activity_screen_has_labels_for_them():
    source = (Path(__file__).resolve().parents[2] / 'homebase/static/js/dialogs/activity.js').read_text()
    assert "'push.device_add'" in source and "'push.device_remove'" in source
