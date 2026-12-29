"""Find them for me: the Ansible server says once which projects, groups and playbooks it has."""
import json
import os
import subprocess
import threading

import pytest
from werkzeug.serving import make_server

from helpers import bearer, key_for
from homebase import database
from test_playbooks import site  # noqa: F401  (the fixture)

FOUND = [{'path': '/lab', 'inventories': [{'path': '', 'groups': {'all': 2, 'web': 1}}], 'playbooks': [{'path': 'site.yml', 'variable': ''}]}]


def look(site):
    script = site.browser.post(f'/api/integrations/{site.id}/look').json['script']
    return script, json.loads(script.split("HOMEBASE_LOOK='")[1].split("'")[0])['key']


def tell(site, key, projects=FOUND):
    return site.app.test_client().post('/api/integrations/found', json={'projects': projects}, headers=bearer(key)).status_code


def answer(site):
    return site.browser.get(f'/api/integrations/{site.id}/look').json


def test_its_key_works_once_and_the_servers_own_stays(site):
    _, key = look(site)
    assert answer(site) == {'waiting': True}
    assert tell(site, key) == 204 and answer(site) == {'projects': FOUND}
    assert tell(site, key) == 401   # gone
    assert site.send({}).status_code == 200


def test_only_that_key_and_only_for_a_while(site):
    _, old = look(site)
    _, key = look(site)
    assert tell(site, old) == 401   # a newer one took its place
    assert tell(site, site.key) == 403 and tell(site, key_for(site.app, 'admin')) == 403
    client = site.app.test_client()
    assert client.post('/api/integrations/runs', json={}, headers=bearer(key)).status_code == 403
    assert client.post('/api/integrations/requests/take', json={'jobs': []}, headers=bearer(key)).status_code == 403
    conn = database.connect(site.app.config['DATABASE_PATH'])
    conn.execute("UPDATE integrations SET look_at = '2026-01-01T00:00:00Z'")
    conn.commit()
    assert tell(site, key) == 403 and answer(site) == {'waiting': True}
    site.browser.delete(f'/api/integrations/{site.id}')
    assert conn.execute('SELECT COUNT(*) FROM api_keys WHERE permissions = ?', ('runs',)).fetchone()[0] == 0
    conn.close()
    script = site.browser.post('/api/integrations', json={'tool': 'script', 'name': 'x', 'owner': 1}).json['id']
    assert site.browser.post(f'/api/integrations/{script}/look').status_code == 400


@pytest.mark.parametrize('bad', [
    None, 'x', ['x'], FOUND * 6, [{}], [{**FOUND[0], 'path': 'lab'}], [{**FOUND[0], 'path': '/a;b'}], [{**FOUND[0], 'path': ['/a']}],
    [{**FOUND[0], 'inventories': [{'path': '', 'groups': {'a b': 1}}]}], [{**FOUND[0], 'inventories': [{'path': '', 'groups': {'a': True}}]}],
    [{**FOUND[0], 'inventories': [{'path': '', 'groups': ['a']}]}], [{**FOUND[0], 'playbooks': [{'path': '<b>.yml'}]}],
    [{**FOUND[0], 'playbooks': [{'path': 'a.yml', 'variable': 'A B'}]}], [{**FOUND[0], 'playbooks': [{'path': 'a.yml'}] * 101}]])
def test_a_bad_list_is_refused(site, bad):
    _, key = look(site)
    assert tell(site, key, bad) == 400 and answer(site) == {'waiting': True}
    assert tell(site, key) == 204   # and the key still works


def test_the_real_command_in_a_real_folder(site, tmp_path):
    home, lab = tmp_path / 'home', tmp_path / 'home/work/lab'
    files = {
        'ansible.cfg': '[defaults]\ninventory = inventory/hosts.ini\n', 'inventory/hosts.ini': '[web]\nx password=SECRET\n',
        'playbooks/maintain.yml': '---\n- name: a\n  hosts: localhost\n- name: b\n  hosts: "{{ target | default(\'none\') }}"\n  vars: {a: SECRET}\n',
        'playbooks/all.yaml': '- hosts: all\n', 'inventory/more.yml': 'all:\n  hosts:\n    x:\n', 'site.yml': '- import_playbook: playbooks/all.yaml\n', 'my book.yml': '- hosts: all\n',
        'playbooks/tasks/one.yml': '- name: x\n  hosts: no\n', 'requirements.yml': 'collections: []\n', '.git/x.yml': '- hosts: all\n',
        'roles/r/tests/test.yml': '- hosts: all\n'}
    for name, text in files.items():
        (lab / name).parent.mkdir(parents=True, exist_ok=True)
        (lab / name).write_text(text)
    for name in ('open', 'has space'):
        (home / name).mkdir()
        (home / name / 'ansible.cfg').write_text('')
    (home / 'open').chmod(0o777)   # anyone could have put a program there for Ansible to run
    (home / 'ansible.cfg').write_text('')   # a project around the project
    (tmp_path / 'bin').mkdir()
    inventory = {'_meta': {'hostvars': {'x': {'password': 'SECRET'}}}, 'all': {'children': ['ungrouped', 'web', 'odd name']},
                 'web': {'hosts': ['x', 'y']}, 'odd name': {'hosts': ['z']}, 'empty': {}, 'ungrouped': {'hosts': ['w']}}
    (tmp_path / 'bin/ansible-inventory').write_text(f"#!/bin/sh\necho \"$PWD\" >> {tmp_path}/ran\necho '{json.dumps(inventory)}'\n")
    (tmp_path / 'bin/ansible-inventory').chmod(0o755)
    before = sorted(str(p) for p in home.rglob('*'))
    script, _ = look(site)
    web = make_server('127.0.0.1', 0, site.app, threaded=True)
    threading.Thread(target=web.serve_forever, daemon=True).start()

    def paste(folder):
        return subprocess.run(['bash', '-c', script.replace('HOMEBASE_URL', f'http://127.0.0.1:{web.server_port}')], cwd=folder, capture_output=True,
                              text=True, timeout=60, env={'HOME': str(home), 'PATH': f'{tmp_path}/bin:/usr/bin:/bin'})
    try:
        done = paste('/')
        again = paste('/')
    finally:
        web.shutdown()
    assert 'Sent that list' in done.stdout, done.stdout + done.stderr
    project, around = [p for p in answer(site)['projects'] if p['path'].startswith(os.path.realpath(home))]
    assert (project['path'], around['path']) == (os.path.realpath(lab), os.path.realpath(home))   # the inner one first
    assert project['inventories'] == [{'path': '', 'groups': {'all': 4, 'web': 2}}, {'path': 'inventory/hosts.ini', 'groups': {'all': 4, 'web': 2}},
                                      {'path': 'inventory/more.yml', 'groups': {'all': 4, 'web': 2}}]
    assert project['playbooks'] == [{'path': 'site.yml', 'variable': ''}, {'path': 'playbooks/all.yaml', 'variable': ''},
                                    {'path': 'playbooks/maintain.yml', 'variable': 'target'}]
    assert 'other users can change it' in done.stdout and 'has a space' in done.stdout
    assert '/open' not in (tmp_path / 'ran').read_text()   # Ansible never ran there
    assert 'SECRET' not in done.stdout + json.dumps(answer(site))
    assert sorted(str(p) for p in home.rglob('*')) == before   # nothing left behind
    assert 'Homebase refused it' in again.stderr
