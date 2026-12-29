"""The optional part of the Ansible setup: a schedule, two playbooks and a first jobs.json, from a few answers."""
import json
import subprocess

import pytest

from homebase.tools import ansible
from test_playbooks import site  # noqa: F401  (the fixture)

FAKES = {
    'ansible-playbook': 'echo "$PWD $*" >> "$HOME/ran"',
    'ansible-inventory': """echo "$PWD $*" >> "$HOME/looked"; echo '{"_meta": {"hostvars": {}}, "all": {"children": ["ungrouped", "site"]}, "ungrouped": {"hosts": ["db"]}, "site": {"children": ["webs"]}, "webs": {"hosts": ["web"]}, "empty": {}}'""",
    'systemctl': 'test -e "$HOME/timer"',
    'crontab': """if [ "$1" = -l ]; then
[ -e "$HOME/broken" ] && { echo "crontabs/x: Permission denied" >&2; exit 1; }
cat "$HOME/cron" 2>/dev/null || { echo "no crontab for me" >&2; exit 1; }
else cat > "$HOME/cron"; fi""",
}


@pytest.fixture
def server(tmp_path, site):
    """An Ansible server with the ordinary setup done, in a folder with an inventory."""
    (tmp_path / 'bin').mkdir()
    for name, body in FAKES.items():
        (tmp_path / 'bin' / name).write_text('#!/bin/sh\n' + body + '\n')
        (tmp_path / 'bin' / name).chmod(0o755)
    (tmp_path / 'project/playbooks').mkdir(parents=True)
    (tmp_path / 'project/playbooks/mine.yml').write_text('mine\n')
    (tmp_path / 'project' / 'inventory').write_text('web\ndb\n')

    class Server:
        home = tmp_path
        here = tmp_path / '.config/homebase'

        def paste(self, folder='.', **answers):
            """What Homebase makes from the answers, pasted in some folder."""
            made = site.browser.post(f'/api/integrations/{site.id}/key', json={'jobs': {'project': '~/project', **answers}})
            assert made.status_code == 201, made.json
            script = made.json['setup'].replace('HOMEBASE_URL', 'http://127.0.0.1:1')
            # The settings point nowhere, and the checker would keep trying: this is about the files.
            script = script.replace('python3 "$here/homebase-jobs.py"', 'python3 "$here/homebase-jobs.py" --dry-run')
            return subprocess.run(['bash', '-c', script], cwd=tmp_path / folder, capture_output=True, text=True, timeout=60,
                                  env={'HOME': str(tmp_path), 'PATH': f'{tmp_path}/bin:/usr/bin:/bin'}).stdout

        def cron(self):
            return (tmp_path / 'cron').read_text().splitlines() if (tmp_path / 'cron').exists() else []
    return Server()


def test_a_new_server_gets_everything_and_only_previews(server):
    (server.home / 'cron').write_text('# mine\n\n0 1 * * * backup\n')
    said = server.paste()
    assert 'Servers in all: db, web' in said and 'Jobs are set up' in said and 'can only preview' in said, said
    jobs = json.loads((server.here / 'jobs.json').read_text())
    assert jobs['project'] == str(server.home / 'project') and 'inventory' not in jobs
    assert [(j['name'], j['playbook']) for j in jobs['jobs']] == [
        ('maintain', f'{server.here}/playbooks/maintain.yml'), ('check-updates', f'{server.here}/playbooks/check-updates.yml')]
    assert not any('run' in job for job in jobs['jobs'])
    assert '"web"' in said and '"runs": false' in said and '"runs": true' not in said   # what Homebase is offered
    cron = server.cron()
    assert cron[:3] == ['# mine', '', '0 1 * * * backup'] and len(cron) == 5   # yours untouched
    assert 'homebase-jobs.py' in cron[3] and f'cd {server.home}/project && ' in cron[4]
    assert (server.home / 'ran').read_text().strip() == f'{server.home}/project -e servers=all {server.here}/playbooks/check-updates.yml'
    assert (server.here / 'playbooks/maintain.yml').read_text() == (ansible.Path(ansible.__file__).parent / 'playbooks/maintain.yml').read_text()
    assert sorted(p.name for p in (server.home / 'project').iterdir()) == ['inventory', 'playbooks']   # nothing added there

    server.paste()   # again: nothing twice
    assert server.cron() == cron and len((server.home / 'ran').read_text().splitlines()) == 1


def test_your_own_playbook_inventory_and_group(server):
    said = server.paste(inventory='inventory', group='site', playbook='playbooks/mine.yml', variable='host', run=True)
    assert 'Servers in site: web' in said and 'can maintain a server for real' in said, said
    jobs = json.loads((server.here / 'jobs.json').read_text())
    assert jobs['inventory'] == 'inventory' and jobs['jobs'][0] == {
        'name': 'maintain', 'label': 'Maintain a server', 'playbook': 'playbooks/mine.yml', 'run': {},
        'inputs': [{'name': 'host', 'label': 'Server', 'values': {'group': 'site'}}]}
    assert (server.home / 'project/playbooks/mine.yml').read_text() == 'mine\n'
    assert (server.home / 'looked').read_text().splitlines()[0] == f'{server.home}/project -i inventory --list'
    assert '-i inventory -e servers=site' in server.cron()[-1] and '-i inventory -e servers=site' in (server.home / 'ran').read_text()


def test_a_server_that_has_jobs_keeps_them(server):
    server.here.mkdir(parents=True)
    mine = json.dumps({'project': str(server.home / 'project'), 'jobs': []})
    (server.here / 'jobs.json').write_text(mine)
    (server.home / 'timer').touch()   # a systemd timer runs the checker
    said = server.paste(group='webs')
    assert 'Kept the jobs.json that is there' in said and '{"group": "webs"}' in said   # and what the answers would make
    assert (server.here / 'jobs.json').read_text() == mine and server.cron() == [] and not (server.home / 'ran').exists()


@pytest.mark.parametrize('answers, said', [
    ({'project': '~/nowhere'}, 'there is no folder ~/nowhere here'),
    ({'inventory': 'hosts.ini'}, 'there is no inventory hosts.ini in'),
    ({'playbook': 'playbooks/other.yml'}, 'there is no playbook playbooks/other.yml in'),
    ({'group': 'ubuntu'}, 'No servers in the group ubuntu. Groups with servers: all, ungrouped, site, webs'),
    ({'group': 'empty'}, 'No servers in the group empty')])
def test_a_wrong_answer_is_said_and_sets_nothing_up(server, answers, said):
    out = server.paste(**answers)
    assert said in out and 'nothing changed for them' in out, out
    assert not (server.here / 'jobs.json').exists() and not (server.here / 'playbooks').exists() and server.cron() == []
    assert (server.home / '.ansible/plugins/callback/homebase.py').exists()   # its results do arrive, with the new key


def test_a_crontab_that_cant_be_read_is_never_replaced(server):
    (server.home / 'cron').write_text('0 1 * * * backup\n')
    (server.home / 'broken').touch()
    assert 'every 2 minutes yourself' in server.paste()
    assert server.cron() == ['0 1 * * * backup']


@pytest.mark.parametrize('answers', [
    'x', [], {}, {'project': 'lab'}, {'project': '/a b'}, {'project': '/a;reboot'}, {'project': '/a$(reboot)'}, {'project': '/a\nreboot'}, {'project': 7},
    {'project': '/' + 'a' * 200}, *({'project': '/a', **more} for more in (
        {'inventory': '-x'}, {'inventory': 'a"b'}, {'group': "a'b"}, {'group': '-x'}, {'group': 'a,b'}, {'group': 'a\nEND_OF_HOMEBASE'},
        {'playbook': '-x.yml'}, {'playbook': 'site'}, {'playbook': '`x`.yml'}, {'variable': 'A-b'}, {'variable': 'x y'}, {'run': 'yes'}, {'run': 1}))])
def test_only_plain_answers_pass_and_the_old_key_stays(site, answers):
    assert site.browser.post(f'/api/integrations/{site.id}/key', json={'jobs': answers}).status_code == 400
    assert site.send({}).status_code == 200   # with the key from before


def test_only_ansible_has_jobs(site):
    assert 'crontab' not in site.browser.post(f'/api/integrations/{site.id}/key', json={}).json['setup']
    script = site.browser.post('/api/integrations', json={'tool': 'script', 'name': 'backup', 'owner': 1}).json['id']
    assert site.browser.post(f'/api/integrations/{script}/key', json={'jobs': {'project': '/a'}}).status_code == 400
