"""Each person's own settings (Home's cog, Edit bottom bar, Profile): the tab order, where Home's widgets go, and the avatar."""
import re
from pathlib import Path

import pytest

from helpers import add_user, admin_session, bearer
from homebase.features import preferences

UNSET = {'weather_days': 3, 'avatar_text': None, 'avatar_color': None, 'background': None, 'avatar_photo': None, 'tour_done': False, 'account_tour_done': False, 'theme': None}
DEFAULT = ['home', 'ideas', 'tasks', 'collections', 'calendar', 'systems']
WIDGETS = ['briefing', 'myday', 'momentum', 'attention', 'systems', 'automation', 'cards', 'epics', 'activity', 'ideas', 'watching', 'weather']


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
    assert prefs(client, alice) == {'tab_order': DEFAULT, 'home_layout': {}, 'home_hidden': [], 'home_tiles': ['tasks', 'ideas'], 'systems_order': [], **UNSET}


def test_each_person_has_their_own_order(ctx):
    client, admin, alice = ctx
    order = ['tasks', 'ideas', 'home', 'calendar', 'collections', 'systems']
    saved = client.patch('/api/preferences', json={'tab_order': order}, headers=bearer(alice))
    assert saved.status_code == 200 and saved.json['tab_order'] == order
    assert prefs(client, alice)['tab_order'] == order
    assert prefs(client, admin)['tab_order'] == DEFAULT
    # It comes with the sign-in check the page makes when it opens.
    assert client.get('/api/auth/me', headers=bearer(alice)).json['preferences']['tab_order'] == order


def test_tabs_left_out_come_last_in_default_order(ctx):
    client, _admin, alice = ctx
    saved = client.patch('/api/preferences', json={'tab_order': ['calendar', 'tasks']}, headers=bearer(alice))
    assert saved.json['tab_order'] == ['calendar', 'tasks', 'home', 'ideas', 'collections', 'systems']


def test_an_order_saved_before_tasks_keeps_its_place():
    # Kanban and Table became Tasks; Automation moved onto Home.
    assert preferences._complete(['automation', 'table', 'ideas', 'kanban']) == ['tasks', 'ideas', 'home', 'collections', 'calendar', 'systems']


def test_null_resets_to_the_default(ctx):
    client, _admin, alice = ctx
    client.patch('/api/preferences', json={'tab_order': ['ideas']}, headers=bearer(alice))
    assert client.patch('/api/preferences', json={'tab_order': None}, headers=bearer(alice)).json['tab_order'] == DEFAULT


@pytest.mark.parametrize('body, message', [
    ({}, 'at least one'),
    ({'theme': 'dark'}, 'Unknown setting'),
    ({'tab_order': 'kanban'}, 'list'),
    ({'tab_order': ['kanban', 'attic']}, 'unknown tab'),
    ({'tab_order': ['tasks', 'tasks']}, 'twice'),
    ({'home_layout': ['cards']}, 'object'),
    ({'home_layout': {'5': [[], [], [], [], []]}}, 'column count'),
    ({'home_layout': {'2': [['cards']]}}, 'list of 2 columns'),
    ({'home_layout': {'1': [['cards', 'kanban']]}}, 'unknown widget'),
    ({'home_layout': {'2': [['cards'], ['cards']]}}, 'twice'),
    ({'home_hidden': 'cards'}, 'list'),
    ({'home_hidden': ['kanban']}, 'unknown widget'),
    ({'home_tiles': 'tasks'}, 'list'),
    ({'weather_days': 6}, '1 to 5'),
    ({'weather_days': 0}, '1 to 5'),
    ({'weather_days': True}, '1 to 5'),
    ({'home_tiles': ['overdue']}, 'unknown tile'),
    ({'home_tiles': ['ideas', 'ideas']}, 'twice'),
    ({'systems_order': 'homebase'}, 'list'),
    ({'systems_order': ['']}, 'list'),
    ({'systems_order': [1]}, 'list'),
    ({'systems_order': ['a', 'a']}, 'twice'),
    ({'avatar_text': ''}, 'avatar_text'),
    ({'avatar_text': 'ABCD'}, 'avatar_text'),
    ({'avatar_text': 'S J'}, 'avatar_text'),
    ({'avatar_text': 'S_'}, 'avatar_text'),
    ({'avatar_text': 5}, 'avatar_text'),
    ({'avatar_color': 'red'}, 'avatar_color'),
    ({'avatar_color': '#fff'}, 'avatar_color'),
    ({'tour_done': 'yes'}, 'tour_done'),
    ({'account_tour_done': 1}, 'account_tour_done'),
])
def test_bad_settings_change_nothing(ctx, body, message):
    client, _admin, alice = ctx
    response = client.patch('/api/preferences', json=body, headers=bearer(alice))
    assert response.status_code == 400 and message in response.json['error']
    assert prefs(client, alice) == {'tab_order': DEFAULT, 'home_layout': {}, 'home_hidden': [], 'home_tiles': ['tasks', 'ideas'], 'systems_order': [], **UNSET}


def test_home_layout_follows_the_person(ctx):
    client, admin, alice = ctx
    layout = {'3': [['activity', 'cards'], ['attention'], []], '1': [['ideas', 'attention']]}
    saved = client.patch('/api/preferences', json={'home_layout': layout}, headers=bearer(alice))
    assert saved.status_code == 200 and saved.json['home_layout'] == layout
    assert saved.json['tab_order'] == DEFAULT
    assert prefs(client, admin)['home_layout'] == {}
    assert client.patch('/api/preferences', json={'home_layout': None}, headers=bearer(alice)).json['home_layout'] == {}


def test_home_layout_saves_one_column_count_at_a_time(ctx):
    """A page open since before another device saved its layout must not erase it."""
    client, _admin, alice = ctx
    phone = {'1': [['ideas', 'attention']]}
    desk = {'3': [['activity'], ['attention'], ['cards']]}
    client.patch('/api/preferences', json={'home_layout': phone}, headers=bearer(alice))
    assert client.patch('/api/preferences', json={'home_layout': desk}, headers=bearer(alice)).json['home_layout'] \
        == {**phone, **desk}
    # null for one count puts just that one back to the default
    assert client.patch('/api/preferences', json={'home_layout': {'3': None}}, headers=bearer(alice)).json['home_layout'] \
        == phone
    assert prefs(client, alice)['home_layout'] == phone
    assert client.patch('/api/preferences', json={'home_layout': {}}, headers=bearer(alice)).json['home_layout'] == phone


def test_the_widgets_match_home():
    script = (Path(preferences.__file__).parents[1] / 'static' / 'js' / 'views' / 'home.js').read_text()
    assert re.search(r"WIDGETS = \[([^\]]*)\]", script).group(1).replace("'", '').replace(' ', '').split(',') \
        == list(preferences.WIDGETS)


def test_avatar_letters_and_colour_are_each_persons_own(ctx):
    client, admin, alice = ctx
    saved = client.patch('/api/preferences', json={'avatar_text': ' sj ', 'avatar_color': '#EF5350'},
                         headers=bearer(alice))
    assert saved.status_code == 200
    assert (saved.json['avatar_text'], saved.json['avatar_color']) == ('SJ', '#ef5350')
    assert prefs(client, admin)['avatar_text'] is None
    # null goes back to the first letter of the name and the theme's colour
    reset = client.patch('/api/preferences', json={'avatar_text': None, 'avatar_color': None}, headers=bearer(alice))
    assert (reset.json['avatar_text'], reset.json['avatar_color']) == (None, None)


def test_the_tour_is_seen_once_per_person(ctx):
    client, admin, alice = ctx
    assert client.patch('/api/preferences', json={'tour_done': True}, headers=bearer(alice)).json['tour_done'] is True
    assert prefs(client, admin)['tour_done'] is False


def test_removed_widgets_are_each_persons_own_and_come_back(ctx):
    client, admin, alice = ctx
    saved = client.patch('/api/preferences', json={'home_hidden': ['ideas', 'momentum', 'ideas']}, headers=bearer(alice))
    assert saved.json['home_hidden'] == ['momentum', 'ideas'] and saved.json['home_layout'] == {}
    assert prefs(client, admin)['home_hidden'] == []
    assert client.patch('/api/preferences', json={'home_hidden': None}, headers=bearer(alice)).json['home_hidden'] == []


def test_systems_keep_their_order(ctx):
    client, admin, alice = ctx
    order = ['integration 2', 'homebase', 'Pi-hole 10.0.0.2']
    client.patch('/api/preferences', json={'systems_order': order}, headers=bearer(alice))
    assert prefs(client, alice)['systems_order'] == order and prefs(client, admin)['systems_order'] == []
    assert client.patch('/api/preferences', json={'systems_order': None}, headers=bearer(alice)).json['systems_order'] == []


def test_home_tiles_keep_their_order_and_can_all_go(ctx):
    client, _admin, alice = ctx
    saved = client.patch('/api/preferences', json={'home_tiles': ['done', 'tasks']}, headers=bearer(alice))
    assert saved.status_code == 200 and prefs(client, alice)['home_tiles'] == ['done', 'tasks']
    client.patch('/api/preferences', json={'home_tiles': []}, headers=bearer(alice))
    assert prefs(client, alice)['home_tiles'] == []
    client.patch('/api/preferences', json={'home_tiles': None}, headers=bearer(alice))
    assert prefs(client, alice)['home_tiles'] == ['tasks', 'ideas']


def test_the_tiles_match_the_page():
    script = (Path(preferences.__file__).parents[1] / 'static' / 'js' / 'views' / 'home.js').read_text()
    assert re.search(r"const TILES = \[([^\]]*)\]", script).group(1).replace("'", '').split(', ') == list(preferences.TILES)
