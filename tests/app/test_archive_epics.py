"""Archiving an epic with its cards, and keeping the two in step afterwards."""
import json

import pytest

from helpers import admin_session, bearer, key_for
from homebase import database
from homebase.app import create_app


@pytest.fixture
def api(app):
    client = app.test_client(use_cookies=False)
    who = {'admin': bearer(admin_session(app)), 'ai': bearer(key_for(app, 'admin', 'ai'))}

    def call(method, path, body=None, user='ai'):
        return client.open('/api' + path, method=method, headers=who[user], json=body)
    return call


def make_epic(api, *statuses):
    epic = api('POST', '/epics', {'title': 'Garage'}).json['id']
    return epic, [api('POST', '/cards', {'title': f'c{i}', 'status': status, 'epic': epic}).json['id']
                  for i, status in enumerate(statuses)]


def board(api):
    return [(c['id'], c['position']) for c in api('GET', '/cards').json]


def archived(api):
    return [e['id'] for e in api('GET', '/archive/epics').json]


def test_archives_the_epic_with_its_cards_and_restores_both(app, api):
    epic, cards = make_epic(api, 'done', 'done')
    other = api('POST', '/cards', {'title': 'other', 'status': 'done'}).json['id']
    result = api('POST', f'/epics/{epic}/archive')
    assert result.status_code == 200 and result.json['card_ids'] == cards
    assert board(api) == [(other, 0)]
    assert api('GET', '/epics').json == [] and archived(api) == [epic]
    assert {c['id'] for c in api('GET', '/archive?q=garage').json['items']} == set(cards)
    assert api('POST', f'/epics/{epic}/archive').status_code == 400
    assert api('PUT', f'/epics/{epic}', {'title': 'x'}).status_code == 400

    assert api('POST', f'/epics/{epic}/restore').json['card_ids'] == cards
    assert board(api) == [(other, 0), (cards[0], 1), (cards[1], 2)]
    assert archived(api) == [] and [e['id'] for e in api('GET', '/epics').json] == [epic]
    assert api('POST', f'/epics/{epic}/restore').status_code == 404
    assert api('POST', '/epics/999/archive').status_code == 404
    log = [json.loads(line) for line in app.config['ACTIVITY_LOG_PATH'].read_text().splitlines()]
    assert [(e['action'], e['card_ids']) for e in log if e['action'].endswith('archive')] == [
        ('epic.archive', cards), ('epic.unarchive', cards)]


def test_refused_unless_every_card_is_done(api):
    epic, cards = make_epic(api, 'done', 'in_progress')
    refused = api('POST', f'/epics/{epic}/archive')
    assert refused.status_code == 400 and '1 of this epic' in refused.json['error']
    assert len(board(api)) == 2 and archived(api) == []
    # A card in the trash doesn't count.
    api('DELETE', f'/cards/{cards[1]}', user='admin')
    assert api('POST', f'/epics/{epic}/archive').json['card_ids'] == cards[:1]


def test_restoring_leaves_cards_that_were_archived_earlier(app, api):
    epic, cards = make_epic(api, 'done', 'done')
    api('POST', f'/cards/{cards[0]}/archive')
    conn = database.connect(app.config['DATABASE_PATH'])
    conn.execute("UPDATE cards SET archived_at = '2026-01-01T00:00:00Z' WHERE id = ?", (cards[0],))
    conn.commit()
    conn.close()
    api('POST', f'/epics/{epic}/archive')
    assert api('POST', f'/epics/{epic}/restore').json['card_ids'] == cards[1:]
    assert board(api) == [(cards[1], 0)]


def test_no_card_can_be_added_to_an_archived_epic(api):
    epic, cards = make_epic(api, 'done')
    loose = api('POST', '/cards', {'title': 'loose'}).json['id']
    api('POST', f'/epics/{epic}/archive')
    assert api('POST', '/cards', {'title': 'new', 'epic': epic}).status_code == 400
    assert api('PUT', f'/cards/{loose}', {'epic': epic}).status_code == 400
    # A card already in it can still be edited, also when the caller sends its epic.
    assert api('PUT', f'/cards/{cards[0]}', {'title': 'renamed', 'epic': epic}).status_code == 200
    assert archived(api) == [epic]


@pytest.mark.parametrize('method, path, body', [
    ('POST', '/archive/{}/restore', None), ('PUT', '/cards/{}', {'status': 'todo'}),
    ('PATCH', '/cards/{}', {'status': 'todo', 'position': 0})])
def test_epic_comes_back_with_a_card_that_returns_to_the_board(app, api, method, path, body):
    epic, cards = make_epic(api, 'done', 'done')
    api('POST', f'/epics/{epic}/archive')
    assert api(method, path.format(cards[0]), body).status_code == 200
    assert archived(api) == [] and [c for c, _ in board(api)] == cards[:1]
    last = json.loads(app.config['ACTIVITY_LOG_PATH'].read_text().splitlines()[-1])
    assert last['changes']['epic_archived_at'][1] is None


def test_epic_comes_back_with_a_card_from_the_trash(api):
    epic, cards = make_epic(api, 'done', 'todo')
    api('DELETE', f'/cards/{cards[1]}', user='admin')
    api('POST', f'/epics/{epic}/archive')
    assert api('POST', f'/trash/{cards[1]}/restore', user='admin').status_code == 200
    assert archived(api) == [] and [c for c, _ in board(api)] == cards[1:]


def test_old_database_gets_the_columns(app):
    path = app.config['DATABASE_PATH']
    conn = database.connect(path)
    conn.execute('ALTER TABLE epics DROP COLUMN archived_by')
    conn.execute('ALTER TABLE epics DROP COLUMN archived_at')
    conn.commit()
    conn.close()
    create_app(path)
    conn = database.connect(path)
    columns = {row['name'] for row in conn.execute('PRAGMA table_info(epics)')}
    conn.close()
    assert {'archived_at', 'archived_by'} <= columns
