"""Ansible: whether its server is up, and the results its playbooks send."""
import json
import socket
import subprocess
import threading
from types import SimpleNamespace

import pytest
from werkzeug.serving import make_server

from helpers import activity_log, bearer, key_for, sign_in
from homebase import database
from homebase.common import sealed
from homebase.common.exchange import write
from homebase.features import playbooks
from homebase.tools import ansible, ansible_callback


def host(result='ok', changed=0, task=''):
    return {'result': result, 'changed': changed, 'task': task}


def run(hosts, playbook='playbooks/site.yml', **over):
    return {'playbook': playbook, 'check': False, 'limited': False, 'seconds': 16, 'hosts': hosts, **over}


@pytest.fixture
def site(make_app, tmp_path):
    """An app with a connected Ansible server, and a way to send as that server."""
    write(tmp_path / 'checks' / 'public.pem', sealed.public_key(sealed.new_private_key()))
    app = make_app(CHECKS_DIR=tmp_path / 'checks')
    browser = sign_in(app)
    made = browser.post('/api/integrations', json={'tool': 'ansible', 'address': '10.0.0.5', 'owner': 1})
    assert made.status_code == 201, made.json

    class Site:
        id = made.json['id']

        def new_key(self):
            self.setup = browser.post(f'/api/integrations/{self.id}/key').json['setup']
            self.key = json.loads(self.setup.split("<<'END_OF_HOMEBASE'\n")[1].split('END_OF_HOMEBASE')[0])['key']

        def send(self, data):
            return app.test_client().post('/api/integrations/runs', json=data, headers=bearer(self.key))

        def system(self):
            return browser.get('/api/systems').json[0]

        def cards(self):
            return {c['title']: (c['status'], c['description']) for c in browser.get('/api/cards').json}
    site = Site()
    site.app, site.browser = app, browser
    site.new_key()
    return site


def test_a_result_is_shown_and_a_failure_is_one_card_until_it_works(site):
    assert site.system()['integration']['connected'] is False
    assert site.send({}).json == {'name': 'Ansible 10.0.0.5'}
    assert site.system()['integration']['connected'] is True and site.system()['integration']['runs'] == []

    failed = run({'web': host('failed', task='Install nginx'), 'db': host('unreachable'), 'pi': host(changed=2)})
    assert site.send(failed).status_code == 200
    assert site.send(failed).status_code == 200
    system = site.system()
    assert system['state'] == 'warning' and system['integration']['runs'][0]['hosts'] == failed['hosts']
    [(title, (status, text))] = site.cards().items()
    assert 'playbooks/site.yml' in title and status == 'todo'
    assert '- db: couldn\'t be reached\n- web: failed at “Install nginx”' in text and 'pi' not in text.split('\n\n')[0]
    assert 'automation' in [i['kind'] for i in site.browser.get('/api/notifications').json['items']]

    assert site.send(run({'other': host()}, playbook='playbooks/backup.yml')).status_code == 200
    assert site.system()['state'] == 'warning'   # another playbook closes nothing
    site.send(run({'web': host(), 'db': host(), 'pi': host()}))
    assert site.system()['state'] == 'ok' and site.cards()[title][0] == 'done'
    assert site.key not in json.dumps([site.system(), activity_log(site.app)])


def test_a_run_says_nothing_about_hosts_it_did_not_get_to(site):
    site.send(run({'web': host('failed'), 'db': host('failed'), 'old': host()}))
    site.send(run({'web': host()}, limited=True))
    assert site.system()['state'] == 'warning'   # db still failed
    site.send(run({'web': host('failed')}))      # stopped before db
    assert {name: entry['result'] for name, entry in site.system()['integration']['runs'][0]['hosts'].items()} == {
        'web': 'failed', 'db': 'failed', 'old': 'ok'}
    site.send(run({'web': host(), 'db': host()}))
    [latest] = site.system()['integration']['runs']
    assert set(latest['hosts']) == {'web', 'db'}   # old has left the inventory


def test_check_runs_are_shown_but_never_alert_or_hide_a_failure(site):
    site.send(run({'web': host('failed')}))
    site.send(run({'web': host(changed=3)}, check=True))
    site.send(run({'web': host('failed')}, playbook='playbooks/x.yml', check=True))
    assert len(site.cards()) == 1 and site.system()['state'] == 'warning'
    assert [r['check'] for r in site.system()['integration']['runs']].count(True) == 2


def test_its_key_does_nothing_else_and_dies_with_it(site):
    send = site.app.test_client()
    report = {'source': 'pihole 10.0.0.2', 'findings': []}
    for method, path, body in (('POST', '/api/automation/report', report), ('GET', '/api/cards', None),
                               ('GET', '/api/systems', None), ('POST', '/api/cards', {'title': 'x'})):
        assert send.open(path, method=method, json=body, headers=bearer(site.key)).status_code == 403
    # No other key, and no browser, can send results.
    assert send.post('/api/integrations/runs', json={}, headers=bearer(key_for(site.app, 'admin'))).status_code == 403
    assert send.post('/api/integrations/runs', json={}, headers=bearer(key_for(site.app, 'admin', 'r', 'reports'))).status_code == 403
    assert site.browser.post('/api/integrations/runs', json={}).status_code == 403

    old = site.key
    site.new_key()
    assert send.post('/api/integrations/runs', json={}, headers=bearer(old)).status_code == 401
    conn = database.connect(site.app.config['DATABASE_PATH'])
    [key] = conn.execute("SELECT id FROM api_keys WHERE permissions = 'runs'").fetchall()
    assert site.browser.patch(f'/api/api-keys/{key["id"]}', json={'permissions': ['cards']}).status_code == 400
    site.send(run({'web': host('failed')}))
    assert site.browser.delete(f'/api/integrations/{site.id}').status_code == 204
    assert site.send({}).status_code == 401 and site.browser.get('/api/systems').json == []
    assert conn.execute('SELECT COUNT(*) FROM integration_runs').fetchone()[0] == 0
    conn.close()


def test_paused_keeps_results_without_alerting(site):
    site.browser.patch(f'/api/integrations/{site.id}', json={'paused': True})
    assert site.send(run({'web': host('failed')})).status_code == 200
    assert site.system()['state'] == 'paused' and site.cards() == {} and len(site.system()['integration']['runs']) == 1


@pytest.mark.parametrize('data', [
    run({}), run([]), run({'web': {}}), run({'web': host('great')}), run({'web': host(changed=-1)}), run({'': host()}),
    run({'web': host()}, playbook=''), run({'web': host()}, check=1), run({'web': host()}, seconds=None),
    run({str(n): host() for n in range(playbooks.HOSTS_MAX + 1)})])
def test_bad_results_are_refused(site, data):
    assert site.send(data).status_code == 400 and site.system()['integration']['runs'] == []


def test_a_huge_failure_still_fits_in_a_card(site):
    assert site.send(run({f'{n}-' + 'h' * 60: host('failed', task='t' * 30) for n in range(400)},
                         playbook='p' * 500)).status_code == 200
    assert len(site.cards()) == 1


def test_only_the_latest_playbooks_are_kept(site, monkeypatch):
    monkeypatch.setattr(playbooks, 'PLAYBOOKS_MAX', 2)
    for name in 'abc':
        site.send(run({'web': host()}, playbook=name))
    assert [r['playbook'] for r in site.system()['integration']['runs']] == ['c', 'b']


def test_up_means_the_machine_answers(tmp_path, monkeypatch):
    with socket.create_server(('127.0.0.1', 0)) as server:
        port = server.getsockname()[1]
        assert ansible.up('127.0.0.1', port)
    assert ansible.up('127.0.0.1', port)   # refused: nothing listens, but the machine is on

    def dead(*_):
        raise TimeoutError
    monkeypatch.setattr(socket, 'create_connection', dead)
    reports, _ = ansible.run('10.0.0.5', '', tmp_path)
    assert reports['ansible']['findings'][0]['severity'] == 'critical' and reports['ansible']['facts'] == [['Server', 'Down']]


def test_the_setup_script_connects_the_server(site, tmp_path):
    """The real script in a real shell, against the real app."""
    server = make_server('127.0.0.1', 0, site.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        script = site.setup.replace('HOMEBASE_URL', f'http://127.0.0.1:{server.server_port}')
        done = subprocess.run(['bash', '-c', script], env={'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'},
                              capture_output=True, text=True, timeout=30)
    finally:
        server.shutdown()
    assert 'Connected to Homebase as Ansible 10.0.0.5' in done.stdout, done.stderr
    assert (tmp_path / '.config/homebase/ansible.json').stat().st_mode & 0o777 == 0o600
    assert site.setup.startswith(' ') and site.system()['integration']['connected'] is True


class Stats:
    def __init__(self, hosts):
        self.processed = self.hosts = hosts

    def summarize(self, name):
        return {'ok': 0, 'failures': 0, 'unreachable': 0, 'changed': 0, 'skipped': 0, **self.hosts[name]}


def test_the_plugin_reports_each_playbook_of_a_command_and_never_breaks_it(monkeypatch):
    sent, warnings = [], []
    monkeypatch.setattr(ansible_callback, 'send', sent.append)
    monkeypatch.setattr(ansible_callback, 'context', SimpleNamespace(CLIARGS={'tags': ('web', 'db'), 'subset': 'a'}))
    plugin = ansible_callback.CallbackModule()
    plugin._display = SimpleNamespace(warning=warnings.append)
    plugin.v2_playbook_on_start(SimpleNamespace(_file_name='/srv/lab/one.yml'))
    named = SimpleNamespace(get_name=lambda: 'a')
    plugin.v2_runner_on_failed(SimpleNamespace(_host=named, _task=SimpleNamespace(get_name=lambda: 'Copy it')))
    plugin.v2_playbook_on_stats(Stats({'a': {'failures': 1}}))
    plugin.v2_playbook_on_start(SimpleNamespace(_file_name='/srv/lab/two.yml'))
    plugin.v2_playbook_on_stats(Stats({'a': {'failures': 1}, 'b': {'ok': 1, 'changed': 1}}))
    assert [(s['playbook'], s['limited'], s['check'], s['hosts']) for s in sent] == [
        ('lab/one.yml --tags web,db', True, False, {'a': host('failed', task='Copy it')}),
        ('lab/two.yml --tags web,db', True, False, {'b': host(changed=1)})]

    def refuse(_):
        raise OSError('down')
    monkeypatch.setattr(ansible_callback, 'send', refuse)
    plugin.v2_playbook_on_stats(Stats({'c': {'ok': 1}}))
    assert 'down' in warnings[0]
