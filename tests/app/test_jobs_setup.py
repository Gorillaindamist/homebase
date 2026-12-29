"""The optional part of the Ansible setup: a schedule, two playbooks and a first jobs.json."""
import json
import subprocess

import pytest

from homebase.tools import ansible
from test_playbooks import site  # noqa: F401  (the fixture)

FAKES = {
    'ansible': 'grep -q . "$PWD/inventory" 2>/dev/null && echo "  hosts (2):" || echo "  hosts (0):"',
    'ansible-playbook': 'echo "$PWD $*" >> "$HOME/ran"',
    'ansible-inventory': """echo '{"_meta": {"hostvars": {}}, "all": {"children": ["ungrouped"]}, "ungrouped": {"hosts": ["web", "db"]}}'""",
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
    (tmp_path / 'project').mkdir()
    (tmp_path / 'project' / 'inventory').write_text('web\ndb\n')

    class Server:
        home = tmp_path
        here = tmp_path / '.config/homebase'

        def paste(self, folder='project'):
            script = site.setup.replace('HOMEBASE_URL', 'http://127.0.0.1:1') + ansible.setup_jobs()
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
    assert 'Jobs are set up' in said and 'can only preview' in said, said
    jobs = json.loads((server.here / 'jobs.json').read_text())
    assert jobs['project'] == str(server.home / 'project') and [j['name'] for j in jobs['jobs']] == ['maintain', 'check-updates']
    assert not any('run' in job for job in jobs['jobs'])
    assert '"web"' in said and '"runs": false' in said and '"runs": true' not in said   # what Homebase is offered
    cron = server.cron()
    assert cron[:3] == ['# mine', '', '0 1 * * * backup'] and len(cron) == 5   # yours untouched
    assert 'homebase-jobs.py' in cron[3] and f'cd {server.home}/project && ' in cron[4]
    assert (server.home / 'ran').read_text().strip() == f'{server.home}/project {server.here}/playbooks/check-updates.yml'
    assert (server.here / 'playbooks/maintain.yml').read_text() == (ansible.Path(ansible.__file__).parent / 'playbooks/maintain.yml').read_text()

    server.paste()   # again: nothing twice
    assert server.cron() == cron and len((server.home / 'ran').read_text().splitlines()) == 1


def test_a_server_that_has_jobs_keeps_them(server):
    server.here.mkdir(parents=True)
    mine = json.dumps({'project': str(server.home / 'project'), 'jobs': []})
    (server.here / 'jobs.json').write_text(mine)
    (server.home / 'timer').touch()   # a systemd timer runs the checker
    assert 'Kept your jobs.json' in server.paste()
    assert (server.here / 'jobs.json').read_text() == mine and server.cron() == [] and not (server.home / 'ran').exists()


def test_a_folder_without_servers_sets_nothing_up(server):
    (server.home / 'empty').mkdir()
    (server.home / 'my project').mkdir()
    assert 'no servers found from this folder' in server.paste('empty')
    assert 'unusual character' in server.paste('my project')
    assert not (server.here / 'jobs.json').exists() and server.cron() == []


def test_a_crontab_that_cant_be_read_is_never_replaced(server):
    (server.home / 'cron').write_text('0 1 * * * backup\n')
    (server.home / 'broken').touch()
    assert 'every 2 minutes yourself' in server.paste()
    assert server.cron() == ['0 1 * * * backup']


def test_only_ansible_gets_it(site):
    assert 'jobs.json' in site.browser.post(f'/api/integrations/{site.id}/key').json['jobs']
    script = site.browser.post('/api/integrations', json={'tool': 'script', 'name': 'backup', 'owner': 1}).json['id']
    assert site.browser.post(f'/api/integrations/{script}/key').json['jobs'] == ''
