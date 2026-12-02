"""Two people, or a person and an AI, editing the same card or epic."""
import pytest

from helpers import admin_session, bearer, key_for


@pytest.fixture
def board(app):
    client = app.test_client(use_cookies=False)
    person, ai = admin_session(app), bearer(key_for(app, 'admin', 'ai'))
    card = client.post('/api/cards', headers=person, json={'title': 'Plan', 'description': 'old'}).json

    def put(who, body):
        return client.put(f"/api/cards/{card['id']}", headers=who, json=body)
    return put, person, ai


def test_fields_left_out_keep_someone_elses_change(board):
    put, person, ai = board
    put(ai, {'description': 'AI notes', 'priority': 'high'})
    saved = put(person, {'title': 'Better plan', 'expected': {'title': 'Plan'}})
    assert saved.status_code == 200
    assert (saved.json['title'], saved.json['description'], saved.json['priority']) == ('Better plan', 'AI notes', 'high')


def test_a_field_changed_since_is_refused_and_nothing_is_saved(board):
    put, person, ai = board
    put(ai, {'description': 'AI notes'})
    refused = put(person, {'title': 'Better plan', 'description': 'mine',
                           'expected': {'title': 'Plan', 'description': 'old'}})
    assert refused.status_code == 409 and 'description' in refused.json['error']
    now = put(person, {}).json
    assert (now['title'], now['description']) == ('Plan', 'AI notes')


def test_expected_compares_owner_epic_and_empty_values(board):
    put, person, _ = board
    expected = {'owner': 1, 'epic': None, 'priority': None, 'due_date': '', 'status': 'todo'}
    assert put(person, {'owner': None, 'status': 'done', 'expected': expected}).status_code == 200
    assert put(person, {'owner': 1, 'expected': {'owner': 1}}).status_code == 409


@pytest.mark.parametrize('expected', ['title', ['title'], {'id': 1}])
def test_bad_expected_is_a_clear_error(board, expected):
    put, person, _ = board
    assert put(person, {'title': 'X', 'expected': expected}).status_code == 400


@pytest.fixture
def epic(app):
    client = app.test_client(use_cookies=False)
    person, ai = admin_session(app), bearer(key_for(app, 'admin', 'ai'))
    made = client.post('/api/epics', headers=person, json={'title': 'Garage', 'description': 'old', 'color': 'blue'}).json

    def put(who, body):
        return client.put(f"/api/epics/{made['id']}", headers=who, json=body)
    return put, person, ai


def test_epic_edits_keep_other_fields_and_refuse_the_same_one(epic):
    put, person, ai = epic
    put(ai, {'description': 'AI notes', 'due_date': '2030-01-01'})
    saved = put(person, {'title': 'Garage remodel', 'color': 'red', 'expected': {'title': 'Garage', 'color': 'blue'}})
    assert saved.status_code == 200
    assert (saved.json['title'], saved.json['color'], saved.json['description'], saved.json['due_date']) == (
        'Garage remodel', 'red', 'AI notes', '2030-01-01')

    refused = put(person, {'status': 'done', 'description': 'mine', 'expected': {'status': 'open', 'description': 'old'}})
    assert refused.status_code == 409 and "epic's description" in refused.json['error']
    now = put(person, {'owner': None, 'expected': {'owner': 1}}).json
    assert (now['status'], now['description'], now['owner_id']) == ('open', 'AI notes', None)


@pytest.mark.parametrize('body', [{'expected': {'title': 'Garage'}}, {'title': 'X', 'expected': {'epic': 1}},
                                  {'title': 'X', 'expected': 'title'}])
def test_bad_expected_on_an_epic_is_a_clear_error(epic, body):
    put, person, _ = epic
    assert put(person, body).status_code == 400
