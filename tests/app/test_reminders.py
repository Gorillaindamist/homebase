"""Private reminders, due-date bell notices, and the Home tab's activity feed."""
from datetime import date, timedelta

import pytest

from helpers import admin_session, bearer, key_for
from homebase.features import reminders as reminder_repo

TODAY = '2026-12-04'


def day(offset):
    return (date.fromisoformat(TODAY) + timedelta(days=offset)).isoformat()


@pytest.fixture
def people(app, monkeypatch):
    """admin plus alice and bob with API keys; "today" is fixed."""
    monkeypatch.setattr(reminder_repo, 'today_local', lambda: TODAY)
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    out = {'admin': {'key': admin, 'id': 1}}
    for name in ('alice', 'bob'):
        created = client.post('/api/users', headers=bearer(admin),
                              json={'username': name, 'password': 'a-secure-password', 'role': 'user'})
        assert created.status_code == 201
        out[name] = {'key': key_for(app, name), 'id': created.json['id']}
    return client, out


def add(client, who, **fields):
    body = {'title': 'Call the plumber', 'remind_on': TODAY, **fields}
    return client.post('/api/reminders', json=body, headers=bearer(who['key']))


def bell(client, who):
    return client.get('/api/notifications', headers=bearer(who['key'])).json


def card_by(client, who, **fields):
    response = client.post('/api/cards', json={'title': 'Fix the gate', **fields}, headers=bearer(who['key']))
    assert response.status_code == 201, response.json
    return response.json


def test_create_list_update_delete(app, people):
    client, p = people
    alice = bearer(p['alice']['key'])
    created = add(client, p['alice'], title='  Renew passport ', note=' form DS-82 ', remind_on=day(3))
    assert created.status_code == 201
    reminder = created.json
    assert (reminder['title'], reminder['note'], reminder['remind_on']) == ('Renew passport', 'form DS-82', day(3))
    add(client, p['alice'], title='Sooner', remind_on=day(1))
    assert [r['title'] for r in client.get('/api/reminders', headers=alice).json] == ['Sooner', 'Renew passport']

    done = client.patch(f"/api/reminders/{reminder['id']}", json={'done': True}, headers=alice)
    assert done.status_code == 200 and done.json['done_at']
    assert [r['title'] for r in client.get('/api/reminders', headers=alice).json] == ['Sooner']
    assert len(client.get('/api/reminders?done=1', headers=alice).json) == 2
    undone = client.patch(f"/api/reminders/{reminder['id']}", json={'done': False, 'title': 'Renew it'},
                          headers=alice)
    assert undone.json['done_at'] is None and undone.json['title'] == 'Renew it'

    assert client.delete(f"/api/reminders/{reminder['id']}", headers=alice).status_code == 204
    assert client.delete(f"/api/reminders/{reminder['id']}", headers=alice).status_code == 404


def test_validation(app, people):
    client, p = people
    assert add(client, p['alice'], title='  ').status_code == 400
    assert add(client, p['alice'], remind_on=None).status_code == 400
    assert add(client, p['alice'], remind_on='next week').status_code == 400
    assert add(client, p['alice'], note='x' * 2001).status_code == 400
    reminder = add(client, p['alice']).json
    patch = client.patch(f"/api/reminders/{reminder['id']}", json={'done': 'yes'},
                         headers=bearer(p['alice']['key']))
    assert patch.status_code == 400


def test_reminders_are_private(app, people):
    client, p = people
    reminder = add(client, p['alice']).json
    for who in (p['bob'], p['admin']):
        headers = bearer(who['key'])
        assert client.get('/api/reminders', headers=headers).json == []
        assert client.patch(f"/api/reminders/{reminder['id']}", json={'done': True},
                            headers=headers).status_code == 404
        assert client.delete(f"/api/reminders/{reminder['id']}", headers=headers).status_code == 404
    assert len(client.get('/api/reminders', headers=bearer(p['alice']['key'])).json) == 1


def test_bell_notifies_due_reminders_once(app, people):
    client, p = people
    add(client, p['alice'], title='Due today')
    add(client, p['alice'], title='Overdue', remind_on=day(-2))
    add(client, p['alice'], title='Later', remind_on=day(1))
    finished = add(client, p['alice'], title='Finished').json
    client.patch(f"/api/reminders/{finished['id']}", json={'done': True}, headers=bearer(p['alice']['key']))

    first = bell(client, p['alice'])
    reminders = [i for i in first['items'] if i['kind'] == 'reminder']
    assert sorted(i['detail'] for i in reminders) == ['Due today', 'Overdue']
    assert all(i['actor'] is None for i in reminders)
    again = bell(client, p['alice'])
    assert len([i for i in again['items'] if i['kind'] == 'reminder']) == 2
    assert [i for i in bell(client, p['bob'])['items'] if i['kind'] == 'reminder'] == []


def test_new_date_notifies_again(app, people):
    client, p = people
    reminder = add(client, p['alice']).json
    bell(client, p['alice'])
    client.patch(f"/api/reminders/{reminder['id']}", json={'remind_on': day(-1)},
                 headers=bearer(p['alice']['key']))
    assert len([i for i in bell(client, p['alice'])['items'] if i['kind'] == 'reminder']) == 2


def due_items(client, who):
    return [(i['card_id'], i['detail']) for i in bell(client, who)['items'] if i['kind'] == 'due']


def test_bell_notifies_owned_cards_coming_due(app, people):
    client, p = people
    alice = p['alice']['id']
    soon = card_by(client, p['admin'], owner=alice, due_date=day(1))
    overdue = card_by(client, p['admin'], owner=alice, due_date=day(-3))
    card_by(client, p['admin'], owner=alice, due_date=day(2))          # not yet
    card_by(client, p['admin'], owner=alice, due_date=day(-8))         # too long ago
    card_by(client, p['admin'], owner=alice, due_date=day(0), status='done')
    card_by(client, p['admin'], owner=p['bob']['id'], due_date=day(0))  # someone else's

    assert sorted(due_items(client, p['alice'])) == sorted([(soon['id'], day(1)), (overdue['id'], day(-3))])
    assert len(due_items(client, p['alice'])) == 2   # once each

    edited = client.put(f"/api/cards/{soon['id']}", json={'due_date': day(0)}, headers=bearer(p['bob']['key']))
    assert edited.status_code == 200, edited.json
    assert (soon['id'], day(0)) in due_items(client, p['alice'])   # a new due date re-arms it


def test_home_activity_shows_others_changes_to_my_cards(app, people):
    client, p = people
    alice = bearer(p['alice']['key'])
    mine = card_by(client, p['alice'], owner=p['alice']['id'])
    theirs = card_by(client, p['bob'], title='Bob card', owner=p['bob']['id'])
    client.post(f"/api/cards/{mine['id']}/comments", json={'body': 'secret text'}, headers=bearer(p['bob']['key']))
    client.patch(f"/api/cards/{mine['id']}", json={'status': 'in_progress', 'position': 0},
                 headers=bearer(p['bob']['key']))
    client.put(f"/api/cards/{mine['id']}", json={'priority': 'high'}, headers=alice)   # my own change
    client.post(f"/api/cards/{theirs['id']}/comments", json={'body': 'hi'}, headers=alice)

    feed = client.get('/api/home/activity', headers=alice).json
    assert [(e['user'], e['action'], e['card_id']) for e in feed] == [
        ('bob', 'card.move', mine['id']), ('bob', 'comment.create', mine['id'])]
    assert feed[0]['status'] == 'in_progress' and 'status' in feed[0]['fields']
    assert all(e['title'] == 'Fix the gate' for e in feed)
    assert 'secret text' not in str(feed)
    assert all('changes' not in e and 'body' not in e for e in feed)
    bobs = client.get('/api/home/activity', headers=bearer(p['bob']['key'])).json
    assert [(e['user'], e['card_id']) for e in bobs] == [('alice', theirs['id'])]
