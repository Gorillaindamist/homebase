"""Who may call each endpoint, checked for every endpoint at once.

POLICY is written by hand, independently of the code: a new endpoint fails
test_every_endpoint_has_a_policy until someone decides who may call it.
Endpoint-specific tests still check that a refused request changed nothing
(updates, restart, certificates, purge).
"""
import re

import pytest

from helpers import admin_session, bearer, key_for
from homebase.features.api_keys import PERMISSIONS
from push_helpers import browser

PUBLIC = 'public'        # no sign-in needed (writes still need the CSRF token)
SIGNED_IN = 'signed in'  # any account, by browser or API key
ADMIN = 'admin'          # an administrator signed in with a password
AUTOMATION = 'automation'  # that, or someone with Automation on top of their role
BROWSER = 'browser'      # any account signed in with a password; API keys refused

POLICY = {
    # Pages and files
    ('GET', '/'): PUBLIC,                          # redirects to /login when signed out
    ('GET', '/login'): PUBLIC,
    ('GET', '/manifest.webmanifest'): PUBLIC,
    ('GET', '/sw.js'): PUBLIC,
    ('GET', '/homebase-ca.cer'): PUBLIC,           # phones install it before signing in
    ('GET', '/static/<path:filename>'): PUBLIC,
    # Signing in
    ('GET', '/api/auth/csrf'): PUBLIC,
    ('POST', '/api/auth/login'): PUBLIC,
    ('POST', '/api/auth/logout'): SIGNED_IN,
    ('GET', '/api/auth/me'): SIGNED_IN,
    ('PATCH', '/api/auth/me'): SIGNED_IN,
    ('PUT', '/api/auth/me/photo'): SIGNED_IN,
    ('DELETE', '/api/auth/me/photo'): SIGNED_IN,
    ('GET', '/api/avatars/<int:user_id>/<int:version>'): SIGNED_IN,
    ('GET', '/api/preferences'): SIGNED_IN,
    # Weather: anyone sees it, admins pick the place
    ('GET', '/api/dashboard'): SIGNED_IN,           # nothing private: today's tasks, systems' health
    ('GET', '/api/dashboard/tasks/<int:card_id>'): SIGNED_IN,
    ('GET', '/api/dashboard/calendar'): SIGNED_IN,
    ('POST', '/api/dashboard/notes'): SIGNED_IN,      # a public idea, like POST /api/ideas
    ('GET', '/api/dashboard/notes'): SIGNED_IN,       # shared notes only
    ('GET', '/api/dashboard/photos'): SIGNED_IN,      # the screensaver: folders ticked for this account
    ('GET', '/api/dashboard/photos/<int:photo_id>'): SIGNED_IN,
    ('GET', '/api/dashboard/background'): SIGNED_IN,
    ('PUT', '/api/collections/background'): SIGNED_IN,   # your own; a dashboard's needs an admin
    ('POST', '/api/dashboard/notes/<int:idea_id>/close'): SIGNED_IN,   # done or removed; the writer is told
    ('GET', '/api/weather'): SIGNED_IN,
    ('GET', '/api/weather/places'): ADMIN,       # asks Open-Meteo from the server
    ('PUT', '/api/weather/place'): ADMIN,
    ('DELETE', '/api/weather/place'): ADMIN,
    ('PATCH', '/api/preferences'): SIGNED_IN,
    # Cards
    ('GET', '/api/workflow'): SIGNED_IN,
    ('GET', '/api/cards'): SIGNED_IN,
    ('POST', '/api/cards'): SIGNED_IN,
    ('GET', '/api/cards/<int:card_id>'): SIGNED_IN,
    ('PUT', '/api/cards/<int:card_id>'): SIGNED_IN,
    ('PATCH', '/api/cards/<int:card_id>'): SIGNED_IN,
    ('DELETE', '/api/cards/<int:card_id>'): SIGNED_IN,    # creators; admins any card
    ('POST', '/api/cards/<int:card_id>/revert'): ADMIN,
    ('GET', '/api/trash'): ADMIN,
    ('DELETE', '/api/trash'): ADMIN,
    ('POST', '/api/trash/<int:card_id>/restore'): ADMIN,
    ('DELETE', '/api/trash/<int:card_id>'): ADMIN,
    # Comments, notifications, watchers
    ('GET', '/api/cards/<int:card_id>/comments'): SIGNED_IN,
    ('POST', '/api/cards/<int:card_id>/comments'): SIGNED_IN,
    ('DELETE', '/api/comments/<int:comment_id>'): SIGNED_IN,  # authors; admins any
    ('GET', '/api/notifications'): SIGNED_IN,
    ('POST', '/api/notifications/read'): SIGNED_IN,
    ('GET', '/api/cards/<int:card_id>/watchers'): SIGNED_IN,
    ('POST', '/api/cards/<int:card_id>/watchers'): SIGNED_IN,
    ('DELETE', '/api/cards/<int:card_id>/watchers/<int:user_id>'): SIGNED_IN,
    # Categories and epics
    ('GET', '/api/categories'): SIGNED_IN,
    ('POST', '/api/categories'): ADMIN,
    ('PUT', '/api/categories/<int:category_id>'): ADMIN,
    ('DELETE', '/api/categories/<int:category_id>'): ADMIN,
    ('GET', '/api/epics'): SIGNED_IN,
    ('POST', '/api/epics'): SIGNED_IN,
    ('GET', '/api/epics/<int:epic_id>'): SIGNED_IN,
    ('PUT', '/api/epics/<int:epic_id>'): SIGNED_IN,
    ('DELETE', '/api/epics/<int:epic_id>'): ADMIN,
    # Archive
    ('GET', '/api/archive'): SIGNED_IN,
    ('POST', '/api/cards/<int:card_id>/archive'): SIGNED_IN,
    ('POST', '/api/archive/<int:card_id>/restore'): SIGNED_IN,
    ('GET', '/api/archive/epics'): SIGNED_IN,
    ('POST', '/api/epics/<int:epic_id>/archive'): SIGNED_IN,
    ('POST', '/api/epics/<int:epic_id>/restore'): SIGNED_IN,
    ('GET', '/api/archive/purge-preview'): ADMIN,
    ('POST', '/api/archive/purge'): ADMIN,
    ('GET', '/api/archive/exports'): ADMIN,
    ('GET', '/api/archive/exports/<name>'): ADMIN,
    # Automation
    ('POST', '/api/automation/report'): SIGNED_IN,
    ('POST', '/api/automation/cards/<int:card_id>/review'): SIGNED_IN,
    ('POST', '/api/automation/cards/<int:card_id>/dismiss'): SIGNED_IN,   # a connected tool's card: admin only, test_playbooks.py
    ('GET', '/api/systems'): AUTOMATION,
    ('DELETE', '/api/systems'): ADMIN,
    ('GET', '/api/integrations/tools'): ADMIN,
    ('POST', '/api/integrations'): ADMIN,
    ('PATCH', '/api/integrations/<int:integration_id>'): ADMIN,
    ('DELETE', '/api/integrations/<int:integration_id>'): ADMIN,
    ('POST', '/api/integrations/test'): ADMIN,
    ('POST', '/api/integrations/<int:integration_id>/key'): ADMIN,
    ('PATCH', '/api/integrations/<int:integration_id>/playbooks'): ADMIN,
    ('POST', '/api/integrations/runs'): SIGNED_IN,   # and only an integration's own key: test_playbooks.py
    ('POST', '/api/integrations/report'): SIGNED_IN,   # and only a script's own key: test_script.py
    ('POST', '/api/integrations/requests/take'): SIGNED_IN,   # and only an Ansible server's own key: test_jobs.py
    ('POST', '/api/integrations/requests/<int:request_id>/progress'): SIGNED_IN,   # likewise
    ('POST', '/api/integrations/requests/<int:request_id>/finish'): SIGNED_IN,   # likewise
    ('POST', '/api/integrations/<int:integration_id>/watch'): ADMIN,
    ('POST', '/api/integrations/<int:integration_id>/look'): ADMIN,
    ('GET', '/api/integrations/<int:integration_id>/look'): ADMIN,
    ('POST', '/api/integrations/found'): SIGNED_IN,   # and only a look's one-time key: test_look.py
    ('POST', '/api/integrations/<int:integration_id>/requests'): AUTOMATION,
    ('DELETE', '/api/integrations/<int:integration_id>/requests/<int:request_id>'): AUTOMATION,
    ('POST', '/api/integrations/<int:integration_id>/requests/<int:request_id>/approve'): AUTOMATION,
    ('POST', '/api/integrations/<int:integration_id>/batches'): AUTOMATION,
    ('POST', '/api/integrations/<int:integration_id>/batches/<int:batch>/approve'): AUTOMATION,
    ('DELETE', '/api/integrations/<int:integration_id>/batches/<int:batch>'): AUTOMATION,
    ('GET', '/api/integrations/test/<token>'): ADMIN,
    # Ideas (each route also checks whose idea it is: see test_ideas.py)
    ('GET', '/api/ideas'): SIGNED_IN,
    ('POST', '/api/ideas'): SIGNED_IN,
    ('GET', '/api/ideas/<int:idea_id>'): SIGNED_IN,
    ('PUT', '/api/ideas/<int:idea_id>'): SIGNED_IN,
    ('DELETE', '/api/ideas/<int:idea_id>'): SIGNED_IN,
    ('POST', '/api/ideas/<int:idea_id>/start'): SIGNED_IN,
    ('PUT', '/api/ideas/<int:idea_id>/position'): SIGNED_IN,
    # Reminders and Home
    ('GET', '/api/reminders'): SIGNED_IN,
    ('POST', '/api/reminders'): SIGNED_IN,
    ('PATCH', '/api/reminders/<int:reminder_id>'): SIGNED_IN,
    ('DELETE', '/api/reminders/<int:reminder_id>'): SIGNED_IN,
    ('POST', '/api/reminders/<int:reminder_id>/card'): SIGNED_IN,
    ('GET', '/api/home/activity'): SIGNED_IN,
    ('GET', '/api/home/momentum'): SIGNED_IN,
    ('GET', '/api/home/my-day'): SIGNED_IN,
    ('GET', '/api/achievements'): SIGNED_IN,
    # Accounts and the Activity log
    ('GET', '/api/users/active'): SIGNED_IN,
    ('GET', '/api/users'): ADMIN,
    ('POST', '/api/users'): ADMIN,
    ('PATCH', '/api/users/<int:user_id>'): ADMIN,
    ('GET', '/api/users/<int:user_id>/api-keys'): ADMIN,
    ('POST', '/api/users/<int:user_id>/api-keys'): ADMIN,
    ('PATCH', '/api/api-keys/<int:key_id>'): ADMIN,
    ('DELETE', '/api/api-keys/<int:key_id>'): ADMIN,
    ('GET', '/api/activity'): ADMIN,
    # Collections: folders and photos (who sees which is checked in test_collections.py)
    ('GET', '/api/collections'): SIGNED_IN,
    ('POST', '/api/collections'): SIGNED_IN,
    ('GET', '/api/collections/<int:folder_id>'): SIGNED_IN,
    ('PATCH', '/api/collections/<int:folder_id>'): SIGNED_IN,   # its owner or an admin
    ('DELETE', '/api/collections/<int:folder_id>'): SIGNED_IN,  # its owner or an admin
    ('POST', '/api/collections/<int:folder_id>/photos'): SIGNED_IN,
    ('GET', '/api/collections/<int:folder_id>/zip'): SIGNED_IN,
    ('DELETE', '/api/photos/<int:photo_id>'): SIGNED_IN,        # who added it, the folder's owner or an admin
    ('GET', '/api/photos/<int:photo_id>/<kind>'): SIGNED_IN,
    ('PUT', '/api/collections/limit'): ADMIN,
    # Server status (the Homebase tile, Settings → Updates and HTTPS)
    ('GET', '/api/status'): ADMIN,
    ('POST', '/api/status/check-update'): ADMIN,
    ('GET', '/api/status/update'): ADMIN,
    ('POST', '/api/status/update'): ADMIN,
    ('POST', '/api/status/restart'): ADMIN,
    ('GET', '/api/status/certificate'): ADMIN,
    ('PUT', '/api/status/certificate'): ADMIN,
    ('DELETE', '/api/status/certificate'): ADMIN,
    ('POST', '/api/status/certificate/request'): ADMIN,
    ('POST', '/api/status/certificate/ca'): ADMIN,
    ('DELETE', '/api/status/certificate/ca'): ADMIN,
    # The assistant: people in a browser ask, admins set up the AI
    ('GET', '/api/assistant'): BROWSER,
    ('POST', '/api/assistant/ask'): BROWSER,
    ('GET', '/api/assistant/briefing'): BROWSER,
    ('POST', '/api/assistant/briefing'): BROWSER,
    ('GET', '/api/assistant/servers'): ADMIN,
    ('POST', '/api/assistant/servers'): ADMIN,
    ('PUT', '/api/assistant/servers/<int:server_id>'): ADMIN,
    ('DELETE', '/api/assistant/servers/<int:server_id>'): ADMIN,
    ('POST', '/api/assistant/servers/<int:server_id>/default'): ADMIN,
    # Phone notifications
    ('GET', '/api/push/config'): BROWSER,
    ('GET', '/api/push/devices'): BROWSER,
    ('PATCH', '/api/push/devices/<int:device_id>'): BROWSER,
    ('DELETE', '/api/push/devices/<int:device_id>'): BROWSER,
    ('GET', '/api/push/preferences'): BROWSER,
    ('PUT', '/api/push/preferences'): BROWSER,
    ('POST', '/api/push/subscribe'): BROWSER,
    ('POST', '/api/push/test'): BROWSER,
}

# What an API key needs for each change that keys can make (SIGNED_IN above).
# None: no permission covers it, so only a key without chosen permissions can.
# Every read needs 'read'.
KEY_PERMISSION = {
    ('POST', '/api/integrations/runs'): None,
    ('POST', '/api/integrations/report'): None,
    ('POST', '/api/integrations/found'): None,
    ('POST', '/api/integrations/requests/take'): None,
    ('POST', '/api/integrations/requests/<int:request_id>/progress'): None,
    ('POST', '/api/integrations/requests/<int:request_id>/finish'): None,
    ('POST', '/api/auth/logout'): None,
    ('PATCH', '/api/auth/me'): None,
    ('PUT', '/api/auth/me/photo'): None,
    ('DELETE', '/api/auth/me/photo'): None,
    ('PATCH', '/api/preferences'): None,
    # Photos: only a key that can do everything (no permission covers them yet).
    ('POST', '/api/collections'): None,
    ('PATCH', '/api/collections/<int:folder_id>'): None,
    ('DELETE', '/api/collections/<int:folder_id>'): None,
    ('POST', '/api/collections/<int:folder_id>/photos'): None,
    ('DELETE', '/api/photos/<int:photo_id>'): None,
    ('PUT', '/api/collections/background'): None,
    ('POST', '/api/cards'): 'cards',
    ('PUT', '/api/cards/<int:card_id>'): 'cards',
    ('PATCH', '/api/cards/<int:card_id>'): 'cards',
    ('DELETE', '/api/cards/<int:card_id>'): 'cards',
    ('POST', '/api/cards/<int:card_id>/comments'): 'cards',
    ('DELETE', '/api/comments/<int:comment_id>'): 'cards',
    ('POST', '/api/notifications/read'): 'cards',
    ('POST', '/api/cards/<int:card_id>/watchers'): 'cards',
    ('DELETE', '/api/cards/<int:card_id>/watchers/<int:user_id>'): 'cards',
    ('POST', '/api/cards/<int:card_id>/archive'): 'cards',
    ('POST', '/api/archive/<int:card_id>/restore'): 'cards',
    ('POST', '/api/epics'): 'epics',
    ('PUT', '/api/epics/<int:epic_id>'): 'epics',
    ('POST', '/api/epics/<int:epic_id>/archive'): 'epics',
    ('POST', '/api/epics/<int:epic_id>/restore'): 'epics',
    ('POST', '/api/automation/report'): 'reports',
    ('POST', '/api/automation/cards/<int:card_id>/review'): 'cards',
    ('POST', '/api/automation/cards/<int:card_id>/dismiss'): 'cards',
    ('POST', '/api/ideas'): 'ideas',
    ('POST', '/api/dashboard/notes'): 'ideas',
    ('POST', '/api/dashboard/notes/<int:idea_id>/close'): 'ideas',
    ('PUT', '/api/ideas/<int:idea_id>'): 'ideas',
    ('DELETE', '/api/ideas/<int:idea_id>'): 'ideas',
    ('POST', '/api/ideas/<int:idea_id>/start'): 'ideas',        # and cards or epics: test_key_permissions.py
    ('PUT', '/api/ideas/<int:idea_id>/position'): 'ideas',
    ('POST', '/api/reminders'): 'reminders',
    ('PATCH', '/api/reminders/<int:reminder_id>'): 'reminders',
    ('DELETE', '/api/reminders/<int:reminder_id>'): 'reminders',
    ('POST', '/api/reminders/<int:reminder_id>/card'): 'reminders',   # and cards
}

WRITES = ('POST', 'PUT', 'PATCH', 'DELETE')


def endpoints(app):
    """{(method, rule): view function} for everything the app serves."""
    return {(method, rule.rule): app.view_functions[rule.endpoint]
            for rule in app.url_map.iter_rules() for method in rule.methods - {'HEAD', 'OPTIONS'}}


def url(rule):
    return re.sub(r'<(?:int:)?\w+>', '1', rule).replace('<path:filename>', 'x')


def with_policy(*policies, methods=None):
    return [(method, rule) for (method, rule), policy in POLICY.items()
            if policy in policies and (methods is None or method in methods)]


def call(client, method, rule, **headers):
    return client.open(url(rule), method=method, json={}, headers=headers)


@pytest.fixture
def user(app):
    """A regular account: a browser signed in with its password, and an API key."""
    response = app.test_client(use_cookies=False).post('/api/users', headers=admin_session(app), json={
        'username': 'alice', 'password': 'a-secure-password', 'role': 'user'})
    assert response.status_code == 201, response.json
    return browser(app, 'alice'), bearer(key_for(app, 'alice'))


def test_every_endpoint_has_a_policy(app):
    served = set(endpoints(app))
    assert sorted(served - set(POLICY)) == [], 'decide who may call these, and add them to POLICY'
    assert sorted(set(POLICY) - served) == [], 'these endpoints are gone: remove them from POLICY'


def test_the_policy_matches_the_admin_decorator(app):
    access = {key: view.access for key, view in endpoints(app).items() if hasattr(view, 'access')}
    assert access == {**dict.fromkeys(with_policy(ADMIN), 'admin'), **dict.fromkeys(with_policy(AUTOMATION), 'automation')}


def test_reads_need_a_sign_in(app):
    client = app.test_client()
    wrong = [(m, r, status) for m, r in with_policy(SIGNED_IN, ADMIN, AUTOMATION, BROWSER, methods=('GET',))
             if (status := call(client, m, r).status_code) != 401]
    assert wrong == []


def test_public_reads_need_no_sign_in(app):
    client = app.test_client()
    assert [(m, r) for m, r in with_policy(PUBLIC, methods=('GET',)) if call(client, m, r).status_code == 401] == []


def test_writes_need_the_csrf_token_even_when_signed_in(app, user):
    """Signed in first, so a missing sign-in can't hide a missing CSRF check."""
    signed_in, _ = user
    token = signed_in.environ_base.pop('HTTP_X_CSRF_TOKEN')
    wrong = []
    for method, rule in with_policy(PUBLIC, SIGNED_IN, ADMIN, AUTOMATION, BROWSER, methods=WRITES):
        for headers in ({}, {'X-CSRF-Token': token[::-1]}):
            response = call(signed_in, method, rule, **headers)
            if response.status_code != 403 or response.json['error'] != 'Invalid CSRF token.':
                wrong.append((method, rule, headers, response.status_code))
    assert wrong == []
    assert signed_in.get('/api/auth/me').status_code == 200   # still signed in: nothing above signed out


def test_admin_endpoints_refuse_a_regular_users_browser(app, user):
    signed_in, _ = user
    wrong = []
    for method, rule in with_policy(ADMIN, AUTOMATION):
        response = call(signed_in, method, rule)
        if response.status_code != 403 or 'access required.' not in response.json['error']:
            wrong.append((method, rule, response.status_code))
    assert wrong == []


def test_admin_endpoints_refuse_automation(app):
    app.test_client(use_cookies=False).post('/api/users', headers=admin_session(app), json={
        'username': 'olivia', 'password': 'a-secure-password', 'role': 'user', 'automation': True})
    signed_in = browser(app, 'olivia')
    answers = {key: call(signed_in, *key) for key in with_policy(ADMIN)}
    assert [(key, r.status_code) for key, r in answers.items()
            if r.status_code != 403 or r.json['error'] != 'Administrator access required.'] == []


def test_browser_endpoints_refuse_api_keys(app, user):
    _, key = user
    client = app.test_client(use_cookies=False)
    wrong = []
    for method, rule in with_policy(BROWSER):
        response = client.open(url(rule), method=method, json={}, headers=key)
        if response.status_code != 403 or 'API keys' not in response.json['error']:
            wrong.append((method, rule, response.status_code))
    assert wrong == []


def test_a_key_does_only_what_its_permissions_say(app):
    """Every endpoint, with one key per permission: refused unless it's the one."""
    assert set(KEY_PERMISSION) == set(with_policy(SIGNED_IN, methods=WRITES)), 'decide which permission each needs'
    admin_session(app)
    client = app.test_client(use_cookies=False)
    wrong = []
    for permission in PERMISSIONS:
        headers = bearer(key_for(app, 'admin', permission, permission))
        for method, rule in POLICY:
            response = client.open(url(rule), method=method, json={}, headers=headers)
            refused = response.status_code == 403 and 'API key' in (response.json or {}).get('error', '')
            policy = POLICY[method, rule]
            if policy in (ADMIN, AUTOMATION, BROWSER):
                allowed = False
            elif method == 'GET':
                allowed = permission == 'read'
            else:
                allowed = KEY_PERMISSION.get((method, rule)) == permission
            # Starting an idea and making a card from a reminder need a second one.
            if allowed and rule.endswith(('/start', '/<int:reminder_id>/card')):
                allowed = False
            if refused is allowed:
                wrong.append((permission, method, rule, response.status_code))
    assert wrong == []
