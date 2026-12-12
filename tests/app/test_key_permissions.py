"""An account's API keys in User Mgmt: several per account, each allowed only some things."""
import json
import sqlite3

import pytest

from helpers import activity_log, add_user, admin_session, bearer, key_for
from homebase import database


@pytest.fixture
def setup(app):
    """client, admin, the AI's account id, and two keys from before permissions."""
    admin = admin_session(app)
    user = add_user(app, admin, 'local-ai')
    return app.test_client(use_cookies=False), admin, user['id'], user['key'], key_for(app, 'local-ai', 'stray')


def make(client, admin, user_id, name, *permissions):
    response = client.post(f'/api/users/{user_id}/api-keys', headers=bearer(admin),
                           json={'name': name, 'permissions': list(permissions)})
    assert response.status_code == 201, response.json
    return response.json['token']


def keys(client, admin, user_id):
    return {k['name']: k for k in client.get(f'/api/users/{user_id}/api-keys', headers=bearer(admin)).json['keys']}


def test_a_new_key_leaves_the_others_working(app, setup):
    client, admin, user_id, old_key, extra_key = setup
    token = make(client, admin, user_id, ' pihole ', 'reports')
    for key in (old_key, extra_key):
        assert client.get('/api/workflow', headers=bearer(key)).status_code == 200
    listed = keys(client, admin, user_id)
    assert listed['pihole']['permissions'] == ['reports'] and listed['pihole']['prefix'] == token[:10]
    assert listed['local-ai']['permissions'] is None   # from before: everything
    users = {u['username']: u for u in client.get('/api/users', headers=bearer(admin)).json}
    assert users['local-ai']['api_key']['count'] == 3 and users['admin']['api_key'] is None

    # The token itself is never stored, listed or logged.
    conn = database.connect(app.config['DATABASE_PATH'])
    stored = ' '.join(str(v) for row in conn.execute('SELECT * FROM api_keys') for v in row)
    conn.close()
    assert token not in stored + json.dumps(listed) + app.config['ACTIVITY_LOG_PATH'].read_text()
    [entry] = activity_log(app, 'apikey.create')
    assert (entry['target_user'], entry['name'], entry['permissions']) == ('local-ai', 'pihole', 'reports')


def test_a_reports_key_sends_reports_and_nothing_else(setup):
    client, admin, user_id, _, _ = setup
    key = bearer(make(client, admin, user_id, 'pihole', 'reports'))
    body = {'source': 'pihole', 'owner': 'admin',
            'findings': [{'fingerprint': 'dns', 'title': 'DNS down', 'severity': 'critical'}]}
    card_id = client.post('/api/automation/report', json=body, headers=key).json['created'][0]
    for method, path in (('GET', '/api/cards'), ('GET', f'/api/cards/{card_id}'), ('PUT', f'/api/cards/{card_id}'),
                         ('DELETE', f'/api/cards/{card_id}'), ('GET', '/api/reminders'), ('GET', '/')):
        response = client.open(path, method=method, json={'title': 'x'}, headers=key)
        assert response.status_code == 403, (method, path)
    assert client.get(f'/api/cards/{card_id}', headers=bearer(admin)).json['title'] == 'DNS down'
    assert client.get('/api/nothing-here', headers=key).status_code == 404
    # The bell says which of the account's programs it was.
    item = client.get('/api/notifications', headers=bearer(admin)).json['items'][0]
    assert (item['actor'], item['actor_key']) == ('local-ai', 'pihole')


def test_a_refusal_names_the_missing_permission(setup):
    client, admin, user_id, _, _ = setup
    key = bearer(make(client, admin, user_id, 'reader', 'read'))
    response = client.post('/api/cards', json={'title': 'x'}, headers=key)
    assert response.status_code == 403 and '“cards” permission' in response.json['error']


def test_the_accounts_own_key_adds_no_name_to_its_notifications(setup):
    client, admin, _, old_key, _ = setup
    admin_id = client.get('/api/auth/me', headers=bearer(admin)).json['user']['id']
    client.post('/api/cards', json={'title': 'x', 'owner': admin_id}, headers=bearer(old_key))
    assert client.get('/api/notifications', headers=bearer(admin)).json['items'][0]['actor_key'] is None


def test_making_something_of_another_kind_needs_both_permissions(setup):
    client, admin, user_id, _, _ = setup
    one = bearer(make(client, admin, user_id, 'one', 'ideas', 'reminders'))
    both = bearer(make(client, admin, user_id, 'both', 'ideas', 'reminders', 'cards'))
    idea = client.post('/api/ideas', json={'title': 'Shed'}, headers=one).json['id']
    reminder = client.post('/api/reminders', json={'title': 'Bins', 'remind_on': '2030-01-01'}, headers=one).json['id']
    assert client.post(f'/api/ideas/{idea}/start', json={}, headers=one).status_code == 403
    assert client.post(f'/api/reminders/{reminder}/card', json={}, headers=one).status_code == 403
    assert client.get('/api/cards', headers=bearer(admin)).json == []
    assert client.post(f'/api/ideas/{idea}/start', json={'as': 'epic'}, headers=both).status_code == 403
    assert client.post(f'/api/ideas/{idea}/start', json={}, headers=both).status_code == 201
    assert client.post(f'/api/reminders/{reminder}/card', json={}, headers=both).status_code == 201


def test_changing_a_key_takes_effect_at_once(app, setup):
    client, admin, user_id, old_key, _ = setup
    key = keys(client, admin, user_id)['local-ai']
    url = f"/api/api-keys/{key['id']}"
    # A new name alone leaves an older key able to do everything.
    assert client.patch(url, json={'name': 'helper'}, headers=bearer(admin)).json['permissions'] is None
    assert client.post('/api/cards', json={'title': 'x'}, headers=bearer(old_key)).status_code == 201
    assert client.patch(url, json={'permissions': ['epics', 'read']}, headers=bearer(admin)).json['permissions'] \
        == ['read', 'epics']
    assert client.post('/api/cards', json={'title': 'x'}, headers=bearer(old_key)).status_code == 403
    assert client.get('/api/cards', headers=bearer(old_key)).status_code == 200
    assert [e['changes'] for e in activity_log(app, 'apikey.update')] == [
        {'name': ['local-ai', 'helper']}, {'permissions': ['everything', 'read,epics']}]


def test_revoking_stops_one_key(app, setup):
    client, admin, user_id, old_key, extra_key = setup
    key_id = keys(client, admin, user_id)['stray']['id']
    assert client.delete(f'/api/api-keys/{key_id}', headers=bearer(admin)).status_code == 204
    assert client.get('/api/workflow', headers=bearer(extra_key)).status_code == 401
    assert client.get('/api/workflow', headers=bearer(old_key)).status_code == 200
    assert client.delete(f'/api/api-keys/{key_id}', headers=bearer(admin)).status_code == 404
    assert [e['name'] for e in activity_log(app, 'apikey.revoke')] == ['stray']


@pytest.mark.parametrize('body', [
    {}, {'name': 'x'}, {'name': 'x', 'permissions': []}, {'name': 'x', 'permissions': 'read'},
    {'name': 'x', 'permissions': None}, {'name': 'x', 'permissions': ['admin']}, {'name': 'x', 'permissions': [1]},
    {'name': ' ', 'permissions': ['read']}, {'name': 'x' * 51, 'permissions': ['read']},
    {'name': 'STRAY', 'permissions': ['read']},   # the account has one
])
def test_bad_keys_are_refused(setup, body):
    client, admin, user_id, _, _ = setup
    assert client.post(f'/api/users/{user_id}/api-keys', json=body, headers=bearer(admin)).status_code == 400
    assert len(keys(client, admin, user_id)) == 2


def test_bad_changes_and_unknown_ids(setup):
    client, admin, user_id, _, _ = setup
    url = f"/api/api-keys/{keys(client, admin, user_id)['stray']['id']}"
    for body in ({}, {'permissions': []}, {'permissions': None}, {'name': 'local-ai'}, {'user_id': 1}):
        assert client.patch(url, json=body, headers=bearer(admin)).status_code == 400, body
    assert client.patch(url, json={'name': 'Stray'}, headers=bearer(admin)).status_code == 200   # its own name
    good = {'name': 'x', 'permissions': ['read']}
    assert client.post('/api/users/9999/api-keys', json=good, headers=bearer(admin)).status_code == 404
    assert client.get('/api/users/9999/api-keys', headers=bearer(admin)).status_code == 404
    assert client.patch('/api/api-keys/9999', json=good, headers=bearer(admin)).status_code == 404


def test_deactivating_a_user_deletes_their_keys_for_good(app, setup):
    client, admin, user_id, old_key, extra_key = setup
    bystander = key_for(app, 'admin', 'bystander')

    def set_active(active):
        response = client.patch(f'/api/users/{user_id}', json={'active': active}, headers=bearer(admin))
        assert response.status_code == 200

    set_active(False)
    assert keys(client, admin, user_id) == {}
    removed = activity_log(app, 'apikey.remove')
    assert len(removed) == 1 and removed[0]['target_user'] == 'local-ai'
    assert removed[0]['revoked_prefixes'] == [old_key[:10], extra_key[:10]]

    # No new key while deactivated, and activating doesn't bring the old ones back.
    good = {'name': 'x', 'permissions': ['read']}
    assert client.post(f'/api/users/{user_id}/api-keys', json=good, headers=bearer(admin)).status_code == 400
    set_active(True)
    for dead in (old_key, extra_key):
        assert client.get('/api/workflow', headers=bearer(dead)).status_code == 401
    assert client.get('/api/workflow', headers=bearer(bystander)).status_code == 200
    assert client.post(f'/api/users/{user_id}/api-keys', json=good, headers=bearer(admin)).status_code == 201


def test_activating_deletes_keys_left_from_before(app, setup):
    """Accounts deactivated by earlier versions kept their keys."""
    client, admin, user_id, old_key, _ = setup
    conn = database.connect(app.config['DATABASE_PATH'])
    conn.execute('UPDATE users SET active = 0 WHERE id = ?', (user_id,))
    conn.commit()
    conn.close()
    assert client.patch(f'/api/users/{user_id}', json={'active': True}, headers=bearer(admin)).status_code == 200
    assert client.get('/api/workflow', headers=bearer(old_key)).status_code == 401


def test_other_account_edits_keep_the_keys(app, setup):
    client, admin, user_id, old_key, _ = setup
    for changes in ({'name': 'Local AI'}, {'password': 'another-password'}, {'role': 'admin'}, {'active': True}):
        assert client.patch(f'/api/users/{user_id}', json=changes, headers=bearer(admin)).status_code == 200
        assert client.get('/api/workflow', headers=bearer(old_key)).status_code == 200


def test_upgrading_keeps_existing_keys_working_as_before(app, setup):
    client, _, _, old_key, _ = setup
    path = app.config['DATABASE_PATH']
    conn = sqlite3.connect(path)
    conn.execute('ALTER TABLE api_keys DROP COLUMN permissions')
    conn.execute('ALTER TABLE notifications DROP COLUMN actor_key')
    conn.commit()
    conn.close()
    database.initialize(path)
    assert client.post('/api/cards', json={'title': 'x'}, headers=bearer(old_key)).status_code == 201
    assert client.get('/api/reminders', headers=bearer(old_key)).status_code == 200
