"""Hidden achievements: found from your finished cards, epics and ideas; kept once found; private."""
import pytest

from helpers import add_user, admin_session, bearer, key_for
from homebase import database
from homebase.features import achievements


@pytest.fixture
def ctx(make_app):
    app = make_app(TIMEZONE='America/Chicago')
    alice = add_user(app, admin_session(app), 'alice')
    return app, app.test_client(use_cookies=False), bearer(key_for(app, 'admin')), alice


def finished(app, owner, completed_at, created_at='2026-01-01T12:00:00Z', due=None):
    """A card in Done, finished at `completed_at` (UTC)."""
    conn = database.connect(app.config['DATABASE_PATH'])
    conn.execute("INSERT INTO cards (title, status, created_at, updated_at, owner_id, due_date, completed_at) "
                 "VALUES ('t', 'done', ?, ?, ?, ?, ?)", (created_at, completed_at, owner, due, completed_at))
    conn.commit()
    conn.close()


def check(client, h):
    return client.get('/api/achievements', headers=h).json


def found(result):
    return {a['key'] for a in result['achievements'] if not a.get('hidden')}


def test_all_hidden_until_found_and_nothing_leaks(ctx):
    _app, client, admin, _alice = ctx
    result = check(client, admin)
    assert (result['found'], result['total'], result['new']) == (0, len(achievements.ACHIEVEMENTS), [])
    assert all(a == {'key': None, 'hidden': True} for a in result['achievements'])


def test_found_once_announced_once_and_kept(ctx):
    app, client, admin, alice = ctx
    card = client.post('/api/cards', json={'title': 't', 'status': 'done'}, headers=admin).json
    first = check(client, admin)
    assert 'first_card' in first['new'] and 'first_card' in found(first)
    assert first['achievements'][0]['name'] == 'First of many' and first['achievements'][0]['unlocked_at']
    again = check(client, admin)
    assert again['new'] == [] and 'first_card' in found(again)
    # Reopening the card doesn't take it away; and it is the admin's, not alice's.
    client.patch(f'/api/cards/{card["id"]}', json={'status': 'todo', 'position': 0}, headers=admin)
    assert 'first_card' in found(check(client, admin))
    assert found(check(client, bearer(alice['key']))) == set()


def test_card_achievements_in_local_time(ctx):
    app, client, admin, _alice = ctx
    # Chicago is UTC-6 in December.
    finished(app, 1, '2026-12-05T11:30:00Z', due='2026-12-05')                  # Sat 5:30: early, weekend, on time
    finished(app, 1, '2026-12-08T05:30:00Z', due='2026-12-03')                  # Mon 23:30 local, 4 days late
    finished(app, 1, '2026-12-09T18:00:00Z', created_at='2026-11-01T12:00:00Z')  # made 38 days before
    assert found(check(client, admin)) == {'first_card', 'right_on_time', 'early_bird', 'weekend_warrior',
                                          'better_late', 'night_owl', 'slow_burn', 'momentum_builder'}


def test_counts_big_day_and_no_beating_an_empty_week(ctx):
    app, client, admin, _alice = ctx
    for hour in range(14, 19):
        finished(app, 1, f'2026-12-09T{hour}:00:00Z')   # five on a Wednesday afternoon
    result = found(check(client, admin))
    assert 'big_day' in result and 'momentum_builder' not in result and 'ten_cards' not in result


def test_epics_and_ideas(ctx):
    _app, client, admin, alice = ctx
    epic = client.post('/api/epics', json={'title': 'E'}, headers=admin).json['id']
    card = client.post('/api/cards', json={'title': 't', 'epic': epic}, headers=admin).json
    client.patch(f'/api/cards/{card["id"]}', json={'status': 'done', 'position': 0}, headers=bearer(alice['key']))
    assert 'first_epic' in found(check(client, bearer(alice['key'])))   # she moved the last card
    assert 'first_epic' not in found(check(client, admin))
    assert check(client, bearer(alice['key']))['completed'] == {'cards': 0, 'epics': 1, 'ideas': 0}   # the card is the admin's
    assert check(client, admin)['completed'] == {'cards': 1, 'epics': 0, 'ideas': 0}
    idea = client.post('/api/ideas', json={'title': 'Shelves'}, headers=admin).json
    assert client.post(f'/api/ideas/{idea["id"]}/start', json={}, headers=admin).status_code in (200, 201)
    assert 'idea_to_action' in found(check(client, admin))
    assert check(client, admin)['completed']['ideas'] == 1
    assert 'idea_card_done' not in found(check(client, admin))   # started, not finished yet
    made = client.get(f'/api/ideas/{idea["id"]}', headers=admin).json['card_id']
    client.patch(f'/api/cards/{made}', json={'status': 'done', 'position': 0}, headers=admin)
    assert 'idea_card_done' in found(check(client, admin))


def test_deleting_never_lowers_the_counts(ctx):
    app, client, admin, _alice = ctx
    session = admin_session(app)   # purging needs a password sign-in
    epic = client.post('/api/epics', json={'title': 'E'}, headers=admin).json['id']
    card = client.post('/api/cards', json={'title': 't', 'epic': epic, 'status': 'done'}, headers=admin).json
    idea = client.post('/api/ideas', json={'title': 'Shelves'}, headers=admin).json
    client.post(f'/api/ideas/{idea["id"]}/start', json={}, headers=admin)
    made = client.get(f'/api/ideas/{idea["id"]}', headers=admin).json['card_id']
    client.patch(f'/api/cards/{made}', json={'status': 'done', 'position': 0}, headers=admin)
    # Nothing read the counts yet: trashing and purging log them first.
    for gone in (card['id'], made):
        client.delete(f'/api/cards/{gone}', headers=admin)
        assert client.delete(f'/api/trash/{gone}', headers=session).status_code == 204
    client.delete(f'/api/epics/{epic}', headers=admin)
    client.delete(f'/api/ideas/{idea["id"]}', headers=admin)
    result = check(client, admin)
    assert result['completed'] == {'cards': 2, 'epics': 1, 'ideas': 1}
    assert {'first_card', 'first_epic', 'idea_to_action', 'idea_card_done'} <= found(result)
    assert client.get('/api/home/momentum', headers=admin).json['total'] == 2


def test_a_reopened_card_leaves_the_count(ctx):
    _app, client, admin, _alice = ctx
    card = client.post('/api/cards', json={'title': 't', 'status': 'done'}, headers=admin).json
    assert check(client, admin)['completed']['cards'] == 1
    client.patch(f'/api/cards/{card["id"]}', json={'status': 'todo', 'position': 0}, headers=admin)
    assert check(client, admin)['completed']['cards'] == 0


def test_keys_are_unique():
    keys = [a[0] for a in achievements.ACHIEVEMENTS]
    assert len(keys) == len(set(keys))
