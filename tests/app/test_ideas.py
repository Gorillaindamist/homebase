"""Ideas: private and public, who may see and change them, starting one as a
card, and the monthly nudge."""
from datetime import datetime, timedelta, timezone

import pytest

from helpers import activity_log, add_user, admin_session, bearer
from homebase import database
from homebase.features import ideas, push


@pytest.fixture
def ctx(app):
    """client, admin, and two regular accounts: alice (a person) and an AI."""
    admin = admin_session(app)
    return (app.test_client(use_cookies=False), admin,
            add_user(app, admin, 'alice')['key'], add_user(app, admin, 'local-ai')['key'])


def new(client, who, **fields):
    response = client.post('/api/ideas', json={'title': 'Build a smoker', **fields}, headers=bearer(who))
    assert response.status_code == 201, response.json
    return response.json


def titles(client, who, scope=None):
    url = '/api/ideas' + (f'?scope={scope}' if scope else '')
    return sorted(i['title'] for i in client.get(url, headers=bearer(who)).json)


def test_an_idea_needs_only_a_title_and_starts_private(ctx):
    client, _admin, alice, _ai = ctx
    idea = new(client, alice)
    assert idea['private'] is True and idea['status'] == 'open'
    assert idea['notes'] == '' and idea['size'] is None and idea['category'] is None
    assert idea['creator_name'] == 'alice'


@pytest.mark.parametrize('body, message', [
    ({'title': ''}, 'title'),
    ({'title': 'x', 'size': 'month'}, 'size'),
    ({'title': 'x', 'private': 'yes'}, 'private'),
    ({'title': 'x', 'category': 'Nope'}, 'category'),
])
def test_bad_fields_are_refused(ctx, body, message):
    client, _admin, alice, _ai = ctx
    response = client.post('/api/ideas', json=body, headers=bearer(alice))
    assert response.status_code == 400 and message in response.json['error']


def test_private_ideas_are_seen_only_by_who_wrote_them(ctx):
    client, admin, alice, ai = ctx
    secret = new(client, alice, title='Surprise trip')
    new(client, alice, title='Garden beds', private=False)
    new(client, admin, title='Admin thought')
    assert titles(client, alice) == ['Garden beds', 'Surprise trip']
    # Everyone else, the AI and the admin included, sees only the public one.
    assert titles(client, ai) == ['Garden beds']
    assert titles(client, admin) == ['Admin thought', 'Garden beds']
    # Someone else's private idea looks the same as one that doesn't exist.
    for who in (ai, admin):
        assert client.get(f"/api/ideas/{secret['id']}", headers=bearer(who)).status_code == 404
        assert client.put(f"/api/ideas/{secret['id']}", json={'title': 'x'}, headers=bearer(who)).status_code == 404
        assert client.delete(f"/api/ideas/{secret['id']}", headers=bearer(who)).status_code == 404


def test_an_ai_adds_an_idea_for_someone(ctx):
    client, _admin, alice, ai = ctx
    added = new(client, ai, title='Smoke a brisket', **{'for': 'alice'})
    assert added['created_by'] != added['added_by'] and added['creator_name'] == 'alice'
    assert added['added_by_name'] == 'local-ai' and added['private'] is True
    # It's alice's now: she sees and starts it; the AI no longer sees the private one.
    assert titles(client, alice, 'mine') == ['Smoke a brisket']
    assert titles(client, ai) == []
    assert client.post(f"/api/ideas/{added['id']}/start", headers=bearer(alice)).status_code == 201
    bad = client.post('/api/ideas', json={'title': 'x', 'for': 'nobody'}, headers=bearer(ai))
    assert bad.status_code == 400 and 'for' in bad.json['error']


def test_scope_mine_shows_only_your_own(ctx):
    client, admin, alice, _ai = ctx
    new(client, alice, title='Mine')
    new(client, admin, title='Shared', private=False)
    assert titles(client, alice) == ['Mine', 'Shared']
    assert titles(client, alice, 'mine') == ['Mine']
    assert client.get('/api/ideas?scope=everyone', headers=bearer(alice)).status_code == 400


def test_only_who_wrote_a_public_idea_changes_or_starts_it(ctx):
    client, admin, alice, ai = ctx
    idea = new(client, alice, private=False)
    for who in (ai, admin):
        assert client.put(f"/api/ideas/{idea['id']}", json={'title': 'x'}, headers=bearer(who)).status_code == 403
        assert client.post(f"/api/ideas/{idea['id']}/start", headers=bearer(who)).status_code == 403
    assert client.delete(f"/api/ideas/{idea['id']}", headers=bearer(ai)).status_code == 403
    # An admin may delete a public one.
    assert client.delete(f"/api/ideas/{idea['id']}", headers=bearer(admin)).status_code == 204
    assert titles(client, alice) == []


def test_edit_park_and_make_public(ctx):
    client, _admin, alice, ai = ctx
    idea = new(client, alice)
    changed = client.put(f"/api/ideas/{idea['id']}", headers=bearer(alice), json={
        'notes': 'Offset smoker, 1/4" steel', 'size': 'project', 'status': 'parked', 'private': False}).json
    assert changed['size'] == 'project' and changed['status'] == 'parked' and changed['private'] is False
    assert titles(client, ai) == ['Build a smoker']
    bad = client.put(f"/api/ideas/{idea['id']}", json={'status': 'started'}, headers=bearer(alice))
    assert bad.status_code == 400 and '/start' in bad.json['error']


def test_ideas_follow_a_category_rename_and_delete(ctx):
    client, admin, alice, _ai = ctx
    category = client.post('/api/categories', json={'name': 'Garden'}, headers=bearer(admin)).json
    idea = new(client, alice, category='Garden')
    client.put(f"/api/categories/{category['id']}", json={'name': 'Yard'}, headers=bearer(admin))
    assert client.get(f"/api/ideas/{idea['id']}", headers=bearer(alice)).json['category'] == 'Yard'
    client.delete(f"/api/categories/{category['id']}", headers=bearer(admin))
    assert client.get(f"/api/ideas/{idea['id']}", headers=bearer(alice)).json['category'] is None
    # It can still be started (a stale name made this a 400).
    assert client.post(f"/api/ideas/{idea['id']}/start", headers=bearer(alice)).status_code == 201


def test_starting_an_idea_makes_a_card(ctx):
    client, admin, alice, _ai = ctx
    client.post('/api/categories', json={'name': 'Outdoors', 'color': 'green'}, headers=bearer(admin))
    idea = new(client, alice, notes='Offset, 1/4" steel', category='Outdoors')
    started = client.post(f"/api/ideas/{idea['id']}/start", headers=bearer(alice))
    assert started.status_code == 201
    card = started.json['card']
    assert card['title'] == 'Build a smoker' and card['description'] == 'Offset, 1/4" steel'
    assert card['category'] == 'Outdoors' and card['status'] == 'todo' and card['owner_name'] == 'alice'
    assert started.json['idea']['status'] == 'started' and started.json['idea']['card_id'] == card['id']
    assert started.json['idea']['card_title'] == 'Build a smoker'
    # Once is enough, and it can't be parked any more.
    assert client.post(f"/api/ideas/{idea['id']}/start", headers=bearer(alice)).status_code == 400
    assert client.put(f"/api/ideas/{idea['id']}", json={'status': 'open'}, headers=bearer(alice)).status_code == 400
    # Its card in the trash: the idea can be started again.
    client.delete(f"/api/cards/{card['id']}", headers=bearer(alice))
    again = client.get(f"/api/ideas/{idea['id']}", headers=bearer(alice)).json
    assert again['card_title'] is None and again['card_status'] is None
    assert client.post(f"/api/ideas/{idea['id']}/start", headers=bearer(alice)).status_code == 201


def test_a_big_idea_starts_as_an_epic(app, ctx):
    client, admin, alice, _ai = ctx
    client.post('/api/categories', json={'name': 'Outdoors', 'color': 'green'}, headers=bearer(admin))
    idea = new(client, alice, title='Build a cabin', notes='Land, permits, foundation', category='Outdoors')
    started = client.post(f"/api/ideas/{idea['id']}/start", json={'as': 'epic'}, headers=bearer(alice))
    assert started.status_code == 201 and 'card' not in started.json
    epic = started.json['epic']
    assert epic['title'] == 'Build a cabin' and epic['description'] == 'Land, permits, foundation'
    assert epic['color'] == 'green' and epic['owner_name'] == 'alice'   # the category's color
    after = started.json['idea']
    assert after['status'] == 'started' and after['epic_id'] == epic['id'] and after['card_id'] is None
    assert after['epic_title'] == 'Build a cabin'
    bad = client.post(f"/api/ideas/{idea['id']}/start", json={'as': 'card'}, headers=bearer(alice))
    assert bad.status_code == 400 and 'project' in bad.json['error']
    assert [e['action'] for e in activity_log(app, 'epic.create')] == ['epic.create']
    # Its epic deleted (admins only): the idea can be started again.
    client.delete(f"/api/epics/{epic['id']}", headers=bearer(admin))
    again = client.get(f"/api/ideas/{idea['id']}", headers=bearer(alice)).json
    assert again['epic_id'] is None and again['epic_title'] is None
    assert client.post(f"/api/ideas/{idea['id']}/start", headers=bearer(alice)).status_code == 201


def test_two_starts_from_the_same_read_make_one_card(app, ctx):
    client, _admin, alice, _ai = ctx
    idea = new(client, alice)
    user_id = idea['created_by']
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        stale = ideas.get_idea(conn, idea['id'], user_id)   # both requests read it before either started it
        with app.app_context():
            ideas.start_idea(conn, stale, user_id)
            with pytest.raises(ideas.ValidationError, match='already started'):
                ideas.start_idea(conn, stale, user_id, 'epic')
        assert conn.execute('SELECT COUNT(*) FROM cards').fetchone()[0] == 1
        assert conn.execute('SELECT COUNT(*) FROM epics').fetchone()[0] == 0
    finally:
        conn.close()


def test_a_failed_epic_start_leaves_no_epic(app, ctx, monkeypatch):
    client, _admin, alice, _ai = ctx
    idea = new(client, alice)

    def broken():
        raise RuntimeError('crash after the epic was made')
    monkeypatch.setattr(ideas, 'utcnow_iso', broken)   # the idea's UPDATE, after create_epic
    app.config['PROPAGATE_EXCEPTIONS'] = False
    assert client.post(f"/api/ideas/{idea['id']}/start", json={'as': 'epic'}, headers=bearer(alice)).status_code == 500
    monkeypatch.undo()
    assert client.get('/api/epics', headers=bearer(alice)).json == []
    assert client.get(f"/api/ideas/{idea['id']}", headers=bearer(alice)).json['status'] == 'open'


def test_starting_as_something_else_is_refused(ctx):
    client, _admin, alice, _ai = ctx
    idea = new(client, alice)
    bad = client.post(f"/api/ideas/{idea['id']}/start", json={'as': 'project'}, headers=bearer(alice))
    assert bad.status_code == 400 and 'card, epic' in bad.json['error']
    assert client.get(f"/api/ideas/{idea['id']}", headers=bearer(alice)).json['status'] == 'open'


def test_an_older_ideas_table_gets_the_epic_column(tmp_path):
    path = tmp_path / 'old.db'
    database.initialize(path)
    conn = database.connect(path)
    conn.execute('DROP TABLE idea_positions')
    conn.execute('ALTER TABLE ideas DROP COLUMN epic_id')
    conn.commit()
    conn.close()
    database.initialize(path)
    conn = database.connect(path)
    assert 'epic_id' in {row['name'] for row in conn.execute('PRAGMA table_info(ideas)')}
    conn.close()


def test_changing_an_idea_rings_nobody(ctx):
    client, admin, alice, _ai = ctx
    idea = new(client, admin, private=False)
    client.put(f"/api/ideas/{idea['id']}", json={'notes': 'more'}, headers=bearer(admin))
    assert client.get('/api/notifications', headers=bearer(alice)).json['items'] == []


def test_private_titles_stay_out_of_the_activity_log(app, ctx):
    client, _admin, alice, _ai = ctx
    new(client, alice, title='Surprise trip')
    new(client, alice, title='Garden beds', private=False)
    logged = [e.get('title') for e in activity_log(app, 'idea.create')]
    assert logged == [None, 'Garden beds']


# ---------------------------------------------------------------- the canvas

def move(client, who, idea_id, x, y):
    return client.put(f'/api/ideas/{idea_id}/position', json={'x': x, 'y': y}, headers=bearer(who))


def test_each_person_arranges_their_own_canvas(ctx):
    client, admin, alice, ai = ctx
    shared = new(client, alice, private=False)
    other = new(client, alice, title='Garden beds')
    assert shared['pos_x'] is None   # not placed yet: the page finds it a spot
    moved = move(client, alice, shared['id'], 0.25, 300.4)
    assert moved.status_code == 200 and (moved.json['pos_x'], moved.json['pos_y']) == (0.25, 300)
    # Someone else moving the public idea doesn't change alice's layout.
    assert move(client, ai, shared['id'], 0.9, 10).status_code == 200
    mine = {i['id']: i for i in client.get('/api/ideas', headers=bearer(alice)).json}
    assert (mine[shared['id']]['pos_x'], mine[shared['id']]['pos_y']) == (0.25, 300)
    # The last one moved is on top.
    move(client, alice, other['id'], 0.5, 0)
    mine = {i['id']: i for i in client.get('/api/ideas', headers=bearer(alice)).json}
    assert mine[other['id']]['pos_z'] > mine[shared['id']]['pos_z']
    # Nobody can move a private idea they can't see.
    assert move(client, admin, other['id'], 0.1, 0).status_code == 404


@pytest.mark.parametrize('x, y', [(-0.1, 0), (1.5, 0), ('a', 0), (True, 0), (0.5, -1), (0.5, 10**6), (0.5, None)])
def test_bad_positions_are_refused(ctx, x, y):
    client, _admin, alice, _ai = ctx
    idea = new(client, alice)
    assert move(client, alice, idea['id'], x, y).status_code == 400


def test_moving_an_idea_is_not_touching_it(app, ctx):
    client, _admin, alice, _ai = ctx
    new(client, alice, title='Old one')
    _age(app, 'Old one', 40)
    idea = client.get('/api/ideas', headers=bearer(alice)).json[0]
    move(client, alice, idea['id'], 0.3, 120)
    assert _nudge(app, datetime.now(timezone.utc).replace(hour=ideas.NUDGE_HOUR)) == 1


def test_deleting_an_idea_drops_its_positions(app, ctx):
    client, _admin, alice, ai = ctx
    idea = new(client, alice, private=False)
    move(client, alice, idea['id'], 0.3, 120)
    move(client, ai, idea['id'], 0.6, 20)
    client.delete(f"/api/ideas/{idea['id']}", headers=bearer(alice))
    conn = _conn(app)
    assert conn.execute('SELECT COUNT(*) FROM idea_positions').fetchone()[0] == 0
    conn.close()


# ---------------------------------------------------------------- the monthly nudge

def _conn(app):
    return database.connect(app.config['DATABASE_PATH'])


def _age(app, title, days):
    """Pretend an idea was last touched `days` ago."""
    stamp = (datetime.now(timezone.utc) - timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ')
    conn = _conn(app)
    conn.execute('UPDATE ideas SET updated_at = ? WHERE title = ?', (stamp, title))
    conn.commit()
    conn.close()


def _nudge(app, when):
    conn = _conn(app)
    try:
        return ideas.monthly_nudges(conn, now=when)
    finally:
        conn.close()


def _bell(client, who):
    return [i for i in client.get('/api/notifications', headers=bearer(who)).json['items'] if i['kind'] == 'ideas']


def test_monthly_nudge_for_ideas_left_alone(app, ctx):
    client, _admin, alice, _ai = ctx
    for title in ('Old one', 'Old two', 'Fresh', 'Parked'):
        new(client, alice, title=title)
    _age(app, 'Old one', 40)
    _age(app, 'Old two', 35)
    _age(app, 'Parked', 90)
    conn = _conn(app)
    conn.execute("UPDATE ideas SET status = 'parked' WHERE title = 'Parked'")
    conn.commit()
    conn.close()
    now = datetime.now(timezone.utc)
    # Not before the morning.
    assert _nudge(app, now.replace(hour=ideas.NUDGE_HOUR - 1)) == 0
    assert _nudge(app, now.replace(hour=ideas.NUDGE_HOUR)) == 1
    bell = _bell(client, alice)
    assert len(bell) == 1 and bell[0]['detail'] == '2'
    # Once a month.
    assert _nudge(app, now.replace(hour=ideas.NUDGE_HOUR + 5)) == 0
    assert _nudge(app, now.replace(hour=ideas.NUDGE_HOUR) + timedelta(days=32)) == 1
    assert push.describe(bell[0], now.date().isoformat()).startswith("You have 2 notes you haven't touched")


def test_no_nudge_without_ideas_left_alone(app, ctx):
    client, _admin, alice, _ai = ctx
    new(client, alice, title='Fresh')
    assert _nudge(app, datetime.now(timezone.utc).replace(hour=ideas.NUDGE_HOUR)) == 0
    assert _bell(client, alice) == []
