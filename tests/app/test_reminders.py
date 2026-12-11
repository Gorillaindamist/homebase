"""Private reminders, due-date bell notices, and the Home tab's activity feed."""
from datetime import date, timedelta

import pytest

from helpers import add_user, admin_session, bearer
from homebase.features import comments as comment_repo
from homebase.features import reminders as reminder_repo

TODAY = '2026-12-04'


def day(offset):
    return (date.fromisoformat(TODAY) + timedelta(days=offset)).isoformat()


@pytest.fixture
def people(app, monkeypatch):
    """admin plus alice and bob with API keys; "today" is fixed."""
    monkeypatch.setattr(reminder_repo, 'today_local', lambda: TODAY)
    admin = admin_session(app)
    out = {'admin': {'key': admin, 'id': 1}, **{name: add_user(app, admin, name) for name in ('alice', 'bob')}}
    return app.test_client(use_cookies=False), out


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
    # Admins read the Activity log, so it never holds a reminder's title.
    alice = bearer(p['alice']['key'])
    client.patch(f"/api/reminders/{reminder['id']}", json={'title': 'Call the doctor'}, headers=alice)
    client.delete(f"/api/reminders/{reminder['id']}", headers=alice)
    log = client.get('/api/activity', headers=p['admin']['key']).json
    entries = [e for e in log if e['action'].startswith('reminder.')]
    assert len(entries) == 3 and not any('title' in e for e in entries)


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


def test_a_due_notice_survives_pruning(app, people, monkeypatch):
    """The notice is how the bell knows a card was announced; pruning it used to announce it again."""
    client, p = people
    monkeypatch.setattr(comment_repo, 'today_local', lambda: TODAY)
    monkeypatch.setattr(comment_repo, 'NOTIFICATIONS_KEPT', 3)
    card_by(client, p['admin'], owner=p['alice']['id'], due_date=day(0))

    def due_ids():
        return [i['id'] for i in bell(client, p['alice'])['items'] if i['kind'] == 'due']
    first = due_ids()
    assert len(first) == 1
    for i in range(5):   # more than NOTIFICATIONS_KEPT newer ones
        card_by(client, p['admin'], owner=p['alice']['id'], title=f'assigned {i}')
    assert due_ids() == first   # the same notice, not a second one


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


# ---- repeating, snooze, cards ------------------------------------------------

@pytest.mark.parametrize('repeat, start, after, expected', [
    ('daily', '2026-12-04', '2026-12-04', '2026-12-05'),
    ('daily', '2026-12-04', '2026-12-10', '2026-12-11'),
    ('weekly', '2026-12-04', '2026-12-04', '2026-12-11'),
    ('weekly', '2026-12-04', '2026-12-20', '2026-12-25'),
    ('weekly', '2026-12-04', '2026-12-01', '2026-12-04'),
    ('monthly', '2026-01-31', '2026-01-31', '2026-02-28'),
    ('monthly', '2026-01-31', '2026-02-28', '2026-03-31'),   # keeps the 31st, no drift
    ('monthly', '2026-12-15', '2026-12-15', '2027-01-15'),
    ('yearly', '2024-02-29', '2024-02-29', '2025-02-28'),
    ('yearly', '2024-02-29', '2027-06-01', '2028-02-29'),
])
def test_next_occurrence(repeat, start, after, expected):
    assert reminder_repo.next_occurrence(repeat, start, after) == expected


def test_done_moves_a_repeating_reminder_on(app, people):
    client, p = people
    alice = bearer(p['alice']['key'])
    weekly = add(client, p['alice'], title='Bins out', remind_on=day(-1), repeat='weekly').json
    assert (weekly['repeat'], weekly['repeat_from']) == ('weekly', day(-1))
    assert [i['detail'] for i in bell(client, p['alice'])['items'] if i['kind'] == 'reminder'] == ['Bins out']

    ticked = client.patch(f"/api/reminders/{weekly['id']}", json={'done': True}, headers=alice).json
    assert (ticked['remind_on'], ticked['done_at']) == (day(6), None)
    ticked = client.patch(f"/api/reminders/{weekly['id']}", json={'done': True}, headers=alice).json
    assert ticked['remind_on'] == day(13)   # ticked early: the one after that

    # Snoozing keeps the schedule: done after a snooze lands back on it.
    client.patch(f"/api/reminders/{weekly['id']}", json={'remind_on': day(15)}, headers=alice)
    assert client.patch(f"/api/reminders/{weekly['id']}", json={'done': True}, headers=alice).json['remind_on'] == day(20)

    # Turning repeat off makes done finish it; a new repeat starts from its date.
    once = client.patch(f"/api/reminders/{weekly['id']}", json={'repeat': None}, headers=alice).json
    assert once['repeat'] is None and once['repeat_from'] is None
    daily = client.patch(f"/api/reminders/{weekly['id']}", json={'repeat': 'daily'}, headers=alice).json
    assert daily['repeat_from'] == daily['remind_on']
    assert add(client, p['alice'], repeat='hourly').status_code == 400


def test_a_repeating_reminder_remembers_its_last_tick_and_undo_puts_it_back(app, people):
    client, p = people
    alice = bearer(p['alice']['key'])
    weekly = add(client, p['alice'], title='Bins out', remind_on=day(-1), repeat='weekly').json
    assert (weekly['last_done_at'], weekly['last_done_on']) == (None, None)
    bell(client, p['alice'])   # notified for day(-1)

    ticked = client.patch(f"/api/reminders/{weekly['id']}", json={'done': True}, headers=alice).json
    assert ticked['last_done_at'] and (ticked['last_done_on'], ticked['remind_on']) == (day(-1), day(6))

    undone = client.patch(f"/api/reminders/{weekly['id']}", json={'done': False}, headers=alice).json
    assert (undone['remind_on'], undone['last_done_at'], undone['last_done_on']) == (day(-1), None, None)
    # Already notified for that date: the bell doesn't ring for it twice.
    assert len([i for i in bell(client, p['alice'])['items'] if i['kind'] == 'reminder']) == 1
    # Nothing to undo now: not done stays a no-op.
    again = client.patch(f"/api/reminders/{weekly['id']}", json={'done': False}, headers=alice).json
    assert again['remind_on'] == day(-1)
    # A new repeat (or none) forgets the last tick: it was on the old schedule.
    client.patch(f"/api/reminders/{weekly['id']}", json={'done': True}, headers=alice)
    once = client.patch(f"/api/reminders/{weekly['id']}", json={'repeat': None}, headers=alice).json
    assert (once['last_done_at'], once['last_done_on']) == (None, None)


def test_a_repeating_reminder_notifies_again_on_its_next_date(app, people, monkeypatch):
    client, p = people
    reminder = add(client, p['alice'], repeat='daily').json
    bell(client, p['alice'])
    client.patch(f"/api/reminders/{reminder['id']}", json={'done': True}, headers=bearer(p['alice']['key']))
    assert len([i for i in bell(client, p['alice'])['items'] if i['kind'] == 'reminder']) == 1
    monkeypatch.setattr(reminder_repo, 'today_local', lambda: day(1))
    assert len([i for i in bell(client, p['alice'])['items'] if i['kind'] == 'reminder']) == 2


def test_bell_notice_carries_the_reminder_for_snoozing(app, people):
    client, p = people
    reminder = add(client, p['alice'], repeat='monthly').json
    item = [i for i in bell(client, p['alice'])['items'] if i['kind'] == 'reminder'][0]
    assert (item['reminder_id'], item['reminder_repeat']) == (reminder['id'], 'monthly')
    client.delete(f"/api/reminders/{reminder['id']}", headers=bearer(p['alice']['key']))
    assert [i for i in bell(client, p['alice'])['items'] if i['kind'] == 'reminder'] == []


def test_reminders_on_a_card(app, people):
    client, p = people
    alice = bearer(p['alice']['key'])
    card = card_by(client, p['bob'], title='Paint the fence')
    other = card_by(client, p['bob'], title='Other')
    linked = add(client, p['alice'], title='', card_id=card['id'], remind_on=day(2)).json
    assert (linked['title'], linked['card_id'], linked['card_title']) == ('Paint the fence', card['id'], 'Paint the fence')
    add(client, p['alice'], title='Ask about colour', card_id=card['id'])
    add(client, p['alice'], card_id=other['id'])
    add(client, p['bob'], card_id=card['id'])   # bob's own, never shown to alice
    titles = [r['title'] for r in client.get(f"/api/reminders?card_id={card['id']}", headers=alice).json]
    assert titles == ['Ask about colour', 'Paint the fence']
    assert client.get('/api/reminders?card_id=x', headers=alice).status_code == 400
    assert add(client, p['alice'], card_id=99999).status_code == 400
    assert add(client, p['alice'], card_id='1').status_code == 400

    # The bell notice opens the card; a trashed card leaves the reminder but drops the link.
    client.patch(f"/api/reminders/{linked['id']}", json={'remind_on': TODAY}, headers=alice)
    item = [i for i in bell(client, p['alice'])['items'] if i['detail'] == 'Paint the fence'][0]
    assert (item['card_id'], item['card_title']) == (card['id'], 'Paint the fence')
    client.delete(f"/api/cards/{card['id']}", headers=bearer(p['bob']['key']))
    after = [r for r in client.get('/api/reminders', headers=alice).json if r['id'] == linked['id']][0]
    assert after['card_title'] is None
    assert add(client, p['alice'], card_id=card['id']).status_code == 400


def test_turn_a_reminder_into_a_card(app, people):
    client, p = people
    alice = bearer(p['alice']['key'])
    reminder = add(client, p['alice'], title='Fix the shed door', note='hinge is loose', remind_on=day(5)).json
    made = client.post(f"/api/reminders/{reminder['id']}/card", headers=alice)
    assert made.status_code == 201
    card, after = made.json['card'], made.json['reminder']
    assert (card['title'], card['description'], card['due_date'], card['owner_id'], card['status']) == \
        ('Fix the shed door', 'hinge is loose', day(5), p['alice']['id'], 'todo')
    assert after['done_at'] and after['card_id'] == card['id']
    assert client.post(f"/api/reminders/{reminder['id']}/card", headers=bearer(p['bob']['key'])).status_code == 404

    repeating = add(client, p['alice'], title='Pay water bill', repeat='monthly').json
    after = client.post(f"/api/reminders/{repeating['id']}/card", headers=alice).json['reminder']
    assert after['done_at'] is None and after['remind_on'] == '2027-01-04'


def test_the_new_card_dialog_decides_what_the_card_says(app, people):
    client, p = people
    alice = bearer(p['alice']['key'])
    reminder = add(client, p['alice'], title='Fix the shed door', note='hinge is loose', remind_on=day(5)).json
    made = client.post(f"/api/reminders/{reminder['id']}/card", headers=alice, json={
        'title': 'Rehang the shed door', 'description': '', 'status': 'in_progress',
        'owner': p['bob']['id'], 'due_date': day(9), 'priority': 'high'})
    assert made.status_code == 201, made.json
    card = made.json['card']
    assert (card['title'], card['description'], card['status'], card['owner_id'], card['due_date'], card['priority']) == \
        ('Rehang the shed door', '', 'in_progress', p['bob']['id'], day(9), 'high')
    assert made.json['reminder']['card_id'] == card['id']


@pytest.mark.parametrize('body', [{'title': ''}, {'status': 'nope'}, ['not', 'an', 'object']])
def test_a_refused_card_leaves_the_reminder_alone(app, people, body):
    client, p = people
    alice = bearer(p['alice']['key'])
    reminder = add(client, p['alice'], title='Fix the shed door', remind_on=day(5)).json
    assert client.post(f"/api/reminders/{reminder['id']}/card", headers=alice, json=body).status_code == 400
    assert client.get('/api/cards', headers=alice).json == []
    after = client.get('/api/reminders', headers=alice).json[0]
    assert after['done_at'] is None and after['card_id'] is None
