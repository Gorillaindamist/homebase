"""Each person's own settings (Customize): the tab order."""
import re
from pathlib import Path

import pytest

from helpers import add_user, admin_session, bearer
from homebase.features import preferences

DEFAULT = ['home', 'kanban', 'table', 'calendar', 'ideas', 'automation']


@pytest.fixture
def ctx(app):
    admin = admin_session(app)
    return app.test_client(use_cookies=False), admin, add_user(app, admin, 'alice')['key']


def prefs(client, who):
    return client.get('/api/preferences', headers=bearer(who)).json


def test_the_tabs_match_the_page():
    page = (Path(preferences.__file__).parents[1] / 'templates' / 'index.html').read_text()
    assert re.findall(r'id="tab-([a-z]+)"', page) == list(preferences.TABS)


def test_default_order_until_changed(ctx):
    client, _admin, alice = ctx
    assert prefs(client, alice) == {'tab_order': DEFAULT}


def test_each_person_has_their_own_order(ctx):
    client, admin, alice = ctx
    order = ['kanban', 'ideas', 'home', 'calendar', 'table', 'automation']
    saved = client.patch('/api/preferences', json={'tab_order': order}, headers=bearer(alice))
    assert saved.status_code == 200 and saved.json['tab_order'] == order
    assert prefs(client, alice)['tab_order'] == order
    assert prefs(client, admin)['tab_order'] == DEFAULT
    # It comes with the sign-in check the page makes when it opens.
    assert client.get('/api/auth/me', headers=bearer(alice)).json['preferences']['tab_order'] == order


def test_tabs_left_out_come_last_in_default_order(ctx):
    client, _admin, alice = ctx
    saved = client.patch('/api/preferences', json={'tab_order': ['ideas', 'kanban']}, headers=bearer(alice))
    assert saved.json['tab_order'] == ['ideas', 'kanban', 'home', 'table', 'calendar', 'automation']


def test_null_resets_to_the_default(ctx):
    client, _admin, alice = ctx
    client.patch('/api/preferences', json={'tab_order': ['ideas']}, headers=bearer(alice))
    assert client.patch('/api/preferences', json={'tab_order': None}, headers=bearer(alice)).json['tab_order'] == DEFAULT


@pytest.mark.parametrize('body, message', [
    ({}, 'at least one'),
    ({'theme': 'dark'}, 'Unknown setting'),
    ({'tab_order': 'kanban'}, 'list'),
    ({'tab_order': ['kanban', 'attic']}, 'unknown tab'),
    ({'tab_order': ['kanban', 'kanban']}, 'twice'),
])
def test_bad_settings_change_nothing(ctx, body, message):
    client, _admin, alice = ctx
    response = client.patch('/api/preferences', json=body, headers=bearer(alice))
    assert response.status_code == 400 and message in response.json['error']
    assert prefs(client, alice)['tab_order'] == DEFAULT
