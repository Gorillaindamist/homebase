"""The new API names (/api/tasks, /api/projects, /api/notes) beside the old ones."""
from helpers import admin_session, bearer


def test_new_paths_take_and_give_new_field_names(app):
    client, h = app.test_client(use_cookies=False), bearer(admin_session(app))

    project = client.post('/api/projects', json={'title': 'Redo the shed'}, headers=h)
    assert project.status_code == 201 and project.json['task_count'] == 0
    assert 'card_count' not in project.json

    task = client.post('/api/tasks', json={'title': 'Buy wood', 'project': project.json['id']}, headers=h)
    assert task.status_code == 201, task.json
    assert task.json['project_id'] == project.json['id'] and 'epic_id' not in task.json
    assert task.json['project_title'] == 'Redo the shed'

    # The old path still answers in the old words, for the same task.
    old = client.get(f"/api/cards/{task.json['id']}", headers=h).json
    assert old['epic_id'] == project.json['id'] and 'project_id' not in old
    assert [t['id'] for t in client.get('/api/tasks', headers=h).json] == [task.json['id']]

    note = client.post('/api/notes', json={'title': 'A smoker'}, headers=h)
    assert note.status_code == 201
    started = client.post(f"/api/notes/{note.json['id']}/start", json={'as': 'project'}, headers=h)
    assert started.status_code == 201, started.json
    assert set(started.json) == {'note', 'project'}
    assert client.get(f"/api/projects/{started.json['project']['id']}", headers=h).status_code == 200


def test_unrenamed_paths_are_left_alone(app):
    client, h = app.test_client(use_cookies=False), bearer(admin_session(app))
    assert client.get('/api/dashboard/notes', headers=h).status_code in (200, 403)
    assert client.get('/api/tasksx', headers=h).status_code == 404
