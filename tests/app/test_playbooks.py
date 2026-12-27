"""Ansible: whether its server is up, and the results its playbooks send."""
import json
import socket
import subprocess
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from werkzeug.serving import make_server

from helpers import activity_log, bearer, key_for, sign_in
from homebase import database
from homebase.common import sealed
from homebase.common.exchange import write
from homebase.features import integrations, playbooks
from homebase.system import scheduler
from homebase.tools import ansible, ansible_callback, server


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


def updates(security=(), other=(), reboot=False):
    return {'security': list(security), 'other': list(other), 'reboot': reboot}


def test_servers_that_need_updates(site):
    """One card per server for security updates and restarts; other updates are only shown."""
    site.send(run({'pi': {**host(), 'updates': updates(['openssl', 'libc6'], ['tmux'], True)},
                   'web': {**host(), 'updates': updates(other=['tmux'])}, 'db': {**host(), 'updates': updates(reboot=True)}}))
    system = site.system()
    assert {h: (len(u['security']), len(u['other']), u['reboot']) for h, u in system['integration']['updates'].items()} == {
        'pi': (2, 1, True), 'web': (0, 1, False), 'db': (0, 0, True)}
    assert [(f['title'], f['severity']) for f in system['findings']] == [
        ('pi needs security updates and a restart', 'high'), ('db needs a restart', 'medium')]
    assert 'libc6, openssl' in site.cards()['pi needs security updates and a restart'][1]

    # A server it couldn't reach still waits for the same updates; a run that doesn't look changes nothing.
    site.send(run({'pi': host('unreachable')}))
    site.send(run({'pi': host(), 'db': host()}, playbook='playbooks/other.yml'))
    site.send(run({'pi': {**host(), 'updates': updates()}}, check=True))
    assert site.cards()['pi needs security updates and a restart'][0] == 'todo'
    site.send(run({h: {**host(), 'updates': updates()} for h in ('pi', 'web', 'db')}, playbook='playbooks/audit.yml'))
    assert site.system()['state'] == 'warning'   # only the playbook that didn't reach pi
    site.send(run({h: {**host(), 'updates': updates()} for h in ('pi', 'web', 'db')}))
    assert site.system()['state'] == 'ok' and {status for status, _ in site.cards().values()} == {'done'}


def test_more_problems_than_a_report_holds_closes_nothing(site):
    many = {f'h{n:03}': {**host(), 'updates': updates(['x'])} for n in range(250)}
    assert site.send(run(many)).status_code == 200
    assert len(site.cards()) == 200
    site.send(run(many))
    assert {status for status, _ in site.cards().values()} == {'todo'}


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


AUDIT = 'playbooks/daily-audit.yml'


def expect(site, expected, playbook=AUDIT):
    return site.browser.patch(f'/api/integrations/{site.id}/playbooks', json={'playbook': playbook, 'expected': expected})


def flag_late(site, **later):
    conn = database.connect(site.app.config['DATABASE_PATH'])
    try:
        with site.app.app_context():
            return integrations.flag_late(conn, datetime.now(timezone.utc) + timedelta(**later))
    finally:
        conn.close()


def test_a_playbook_that_stops_running_is_one_card_until_it_runs(site):
    title = f'Playbook {AUDIT} didn\'t run'
    site.send(run({'web': host()}, playbook=AUDIT))
    site.send(run({'web': host()}, playbook='by-hand.yml'))
    assert flag_late(site, days=99) == 0   # nobody said it should
    assert expect(site, 'day').status_code == 200
    assert flag_late(site, hours=25) == 0 and site.system()['state'] == 'ok'
    assert flag_late(site, hours=27) == 1 and flag_late(site, hours=28) == 0
    assert {name: status for name, (status, _) in site.cards().items()} == {title: 'todo'}
    assert 'automation' in [i['kind'] for i in site.browser.get('/api/notifications').json['items']]
    assert {r['playbook']: r['late'] for r in site.system()['integration']['runs']} == {AUDIT: True, 'by-hand.yml': False}

    site.send(run({'web': host()}, playbook='by-hand.yml'))
    site.send(run({'web': host()}, playbook=AUDIT, check=True))
    assert site.cards()[title][0] == 'todo'    # neither is the audit
    site.send(run({'web': host()}, playbook=AUDIT))
    assert site.cards()[title][0] == 'done' and site.system()['state'] == 'ok'
    assert flag_late(site, hours=27) == 1 and site.cards()[title][0] == 'todo'   # still expected


def test_a_playbook_that_is_no_longer_expected_closes_its_card(site):
    site.send(run({'web': host()}, playbook=AUDIT))
    expect(site, 'week')
    assert flag_late(site, days=6) == 0 and flag_late(site, days=8) == 1
    assert expect(site, '').status_code == 200
    assert [status for status, _ in site.cards().values()] == ['done'] and flag_late(site, days=99) == 0
    assert 'should run every' in json.dumps(activity_log(site.app))


def test_a_paused_server_has_no_late_playbooks(site):
    site.send(run({'web': host()}, playbook=AUDIT))
    expect(site, 'day')
    site.browser.patch(f'/api/integrations/{site.id}', json={'paused': True})
    assert flag_late(site, days=9) == 0 and site.cards() == {}


def pause(site, paused):
    assert site.browser.patch(f'/api/integrations/{site.id}', json={'paused': paused}).status_code == 200


def open_cards(site):
    return sorted(title for title, (status, _) in site.cards().items() if status != 'done')


def ran_long_ago(site):
    conn = database.connect(site.app.config['DATABASE_PATH'])
    conn.execute("UPDATE integration_runs SET ran_at = '2026-01-01T00:00:00Z'")
    conn.commit()
    conn.close()


@pytest.mark.parametrize('scheduled', ['before', 'during'])
def test_resuming_alerts_about_a_playbook_already_overdue(site, scheduled):
    site.send(run({'web': host()}, playbook=AUDIT))
    if scheduled == 'before':
        expect(site, 'day')
    pause(site, True)
    ran_long_ago(site)
    if scheduled == 'during':
        expect(site, 'day')   # marks it late, with no card while paused
    assert open_cards(site) == []
    pause(site, False)
    assert open_cards(site) == [f"Playbook {AUDIT} didn't run"]
    assert any(e['action'] == 'card.create' for e in activity_log(site.app))
    assert flag_late(site) == 0   # already told
    site.send(run({'web': host()}, playbook=AUDIT))
    assert open_cards(site) == []


def test_resuming_catches_up_with_results_sent_during_the_pause(site):
    site.send(run({'web': host('failed')}, playbook='fixed.yml'))
    site.send(run({'web': host()}, playbook='broken.yml'))
    site.send(run({'web': {**host(), 'updates': updates(['openssl'])}}, playbook='updates.yml'))
    pause(site, True)
    site.send(run({'web': host()}, playbook='fixed.yml'))
    site.send(run({'web': host('failed')}, playbook='broken.yml'))
    site.send(run({'web': {**host(), 'updates': updates()}}, playbook='updates.yml'))
    assert len(open_cards(site)) == 2   # untouched while paused
    site.browser.patch(f'/api/integrations/{site.id}', json={'every': 10})
    assert len(open_cards(site)) == 2   # a change that doesn't resume it
    pause(site, False)
    assert open_cards(site) == ["Playbook broken.yml didn't work on every host"]


def test_resuming_an_overdue_playbook_that_ran_again_stays_quiet(site):
    site.send(run({'web': host()}, playbook=AUDIT))
    expect(site, 'day')
    assert flag_late(site, days=2) == 1
    pause(site, True)
    site.send(run({'web': host()}, playbook=AUDIT))
    pause(site, False)
    assert open_cards(site) == []


def test_resuming_without_results_makes_nothing_up(site):
    pause(site, True)
    pause(site, False)
    assert site.system()['state'] == 'waiting' and site.cards() == {}


def test_a_result_that_races_the_resume_is_not_missed(site):
    """The request read "paused" before the resume was saved."""
    pause(site, True)
    conn = database.connect(site.app.config['DATABASE_PATH'])
    stale = integrations.get(conn, site.id)
    pause(site, False)
    with site.app.app_context():
        assert integrations.take_run(conn, stale, run({'web': host('failed')})) is not None
        site.browser.delete(f'/api/integrations/{site.id}')
        assert integrations.take_run(conn, stale, run({'web': host('failed')})) is None   # deleted meanwhile
    conn.close()


def test_the_background_worker_looks_for_late_playbooks(site):
    site.send(run({'web': host()}, playbook=AUDIT))
    expect(site, 'day')
    conn = database.connect(site.app.config['DATABASE_PATH'])
    conn.execute("UPDATE integration_runs SET ran_at = '2026-01-01T00:00:00Z'")
    conn.commit()
    conn.close()
    worker = scheduler.Scheduler(site.app.config['DATABASE_PATH'], app=site.app)
    try:
        assert worker.tick()['late'] == 1 and worker.tick()['late'] == 0
    finally:
        worker.release()


def test_only_a_known_playbook_can_be_expected(site):
    site.send(run({'web': host()}, playbook=AUDIT))
    site.send(run({'web': host()}, playbook='only-check.yml', check=True))
    for expected, playbook in (('hour', AUDIT), (None, AUDIT), (1, AUDIT), ('day', 'x.yml'), ('day', None),
                               ('day', ['x']), ('day', 'only-check.yml')):
        assert expect(site, expected, playbook).status_code == 400
    assert site.browser.patch('/api/integrations/99/playbooks', json={'playbook': AUDIT, 'expected': 'day'}).status_code == 404


def test_a_long_name_can_be_late_and_an_expected_playbook_is_kept(site, monkeypatch):
    long = 'p' * playbooks.NAME_MAX_LENGTH
    monkeypatch.setattr(playbooks, 'PLAYBOOKS_MAX', 2)
    site.send(run({'web': host()}, playbook=long))
    expect(site, 'month', long)
    for name in 'abc':
        site.send(run({'web': host()}, playbook=name))
    assert {r['playbook'] for r in site.system()['integration']['runs']} == {'b', 'c', long}   # kept besides the latest two
    assert flag_late(site, days=32) == 1


def test_paused_keeps_results_without_alerting(site):
    site.browser.patch(f'/api/integrations/{site.id}', json={'paused': True})
    assert site.send(run({'web': host('failed')})).status_code == 200
    assert site.system()['state'] == 'paused' and site.cards() == {} and len(site.system()['integration']['runs']) == 1


@pytest.mark.parametrize('data', [
    run({}), run([]), run({'web': {}}), run({'web': host('great')}), run({'web': host(changed=-1)}), run({'': host()}),
    run({'web': host()}, playbook=''), run({'web': host()}, check=1), run({'web': host()}, seconds=None), run({'web': {**host(), 'updates': {}}}),
    run({'web': {**host(), 'updates': updates(['x'], [5])}}),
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


def test_scheduled_playbooks_never_push_out_a_new_failure(site, monkeypatch):
    monkeypatch.setattr(playbooks, 'PLAYBOOKS_MAX', 1)
    site.send(run({'web': host()}, playbook=AUDIT))
    assert expect(site, 'day').status_code == 200
    site.send(run({'web': host('failed')}, playbook='new.yml'))
    assert open_cards(site) == ["Playbook new.yml didn't work on every host"]
    # as many schedules as that too, and changing or dropping one always works
    assert expect(site, 'day', 'new.yml').status_code == 400
    assert expect(site, 'week').status_code == 200 and expect(site, '').status_code == 200
    assert expect(site, 'day', 'new.yml').status_code == 200


@pytest.mark.parametrize('problem', [host('failed'), {**host(), 'updates': updates(['openssl'])}, {**host(), 'updates': updates(reboot=True)}])
def test_newer_playbooks_never_close_an_older_ones_card(site, monkeypatch, problem):
    monkeypatch.setattr(playbooks, 'PLAYBOOKS_MAX', 2)
    site.send(run({'web': problem}, playbook='old.yml'))
    for name in 'abc':
        site.send(run({'web': host()}, playbook=name))
    assert len(open_cards(site)) == 1
    assert {r['playbook'] for r in site.system()['integration']['runs']} == {'old.yml', 'c'}
    site.send(run({'web': {**host(), 'updates': updates()}}, playbook='old.yml'))
    assert open_cards(site) == []


def test_up_means_the_machine_answers(tmp_path, monkeypatch):
    with socket.create_server(('127.0.0.1', 0)) as listening:
        port = listening.getsockname()[1]
        assert server.knock('127.0.0.1', port) == 'Open'
    assert server.knock('127.0.0.1', port) == 'Closed'
    for answers, up in (({22: 'Open'}, True), ({22: 'No answer', 445: 'Closed'}, True), ({}, False)):
        monkeypatch.setattr(server, 'knock', lambda _, port: answers.get(port, 'No answer'))
        for tool, kind in ((server, 'server'), (ansible, 'ansible')):
            report = tool.run('10.0.0.5', '', tmp_path)[0][kind]
            assert report['facts'][0] == ['Server', 'Up' if up else 'Down']
            assert [f['severity'] for f in report['findings']] == ([] if up else ['critical'])


@pytest.mark.parametrize('answers, title', [
    ({8080: 'Open'}, None), ({8080: 'Open', 22: 'Open'}, None),
    ({22: 'Open'}, 'Nothing answers on port 8080'), ({8080: 'Closed'}, 'Nothing answers on port 8080'),
    ({}, "The machine doesn't answer")])
def test_a_port_means_the_application(tmp_path, monkeypatch, answers, title):
    monkeypatch.setattr(server, 'knock', lambda _, port: answers.get(port, 'No answer'))
    report = server.run('10.0.0.5:8080', '', tmp_path)[0]['server']
    assert [f['title'] for f in report['findings']] == ([f'[10.0.0.5:8080] {title}'] if title else [])
    assert report['facts'][0] == ['Port 8080', answers.get(8080, 'No answer')]


def test_ipv6_addresses_are_read_right(tmp_path, monkeypatch):
    asked = set()
    monkeypatch.setattr(server, 'knock', lambda host, port: asked.add((host, port)) or 'Open')
    server.run('fd00::2', '', tmp_path)
    server.run('[fd00::3]:81', '', tmp_path)
    assert {host for host, _ in asked} == {'fd00::2', 'fd00::3'} and ('fd00::3', 81) in asked


def test_the_setup_script_connects_the_server(site, tmp_path):
    """The real script in a real shell, against the real app."""
    web = make_server('127.0.0.1', 0, site.app, threaded=True)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        script = site.setup.replace('HOMEBASE_URL', f'http://127.0.0.1:{web.server_port}')
        done = subprocess.run(['bash', '-c', script], env={'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'},
                              capture_output=True, text=True, timeout=30)
    finally:
        web.shutdown()
    assert 'Connected to Homebase as Ansible 10.0.0.5' in done.stdout, done.stderr
    assert (tmp_path / f'.config/homebase/ansible.d/127.0.0.1-{web.server_port}.json').stat().st_mode & 0o777 == 0o600
    assert site.setup.startswith(' ') and site.system()['integration']['connected'] is True


LINES = ['Listing...', 'openssl/noble-updates,noble-security 3.0.13 amd64 [upgradable from: 3.0.12]',
         'dbus/stable-security 1.16.6-0+deb13u1 amd64 [upgradable from: 1.16.2-2]',
         'docker-ce/resolute 5:29.10.2-1~ubuntu.26.04~resolute amd64 [upgradable from: 5:29.10.1-1]', 'SECRET=1']


@pytest.mark.parametrize('results, found', [
    ([({'cmd': ['apt', 'list', '--upgradable'], 'rc': 0, 'stdout_lines': LINES}, {})], (['openssl', 'dbus'], ['docker-ce'], False)),
    ([({'cmd': 'apt list --upgradable 2>/dev/null | grep upgradable', 'rc': 1, 'stdout_lines': []}, {}),
      ({'stat': {'exists': True}}, {'path': '/var/run/reboot-required'})], ([], [], True)),
    ([({'cmd': 'apt list --upgradeable', 'rc': 0, 'stdout_lines': []}, {}),
      ({'cmd': ['test', '-f', '/run/reboot-required'], 'rc': 1}, {})], ([], [], False)),
    ([({'cmd': ['apt', 'list', '--upgradable'], 'rc': 100, 'stdout_lines': []}, {})], None),
    ([({'stat': {'exists': True}}, {'path': '/run/reboot-required'})], None),   # says nothing about updates
    ([({'cmd': 'cat list', 'rc': 0, 'stdout_lines': LINES}, {}), ({'censored': 'no_log'}, {})], None)])
def test_the_plugin_finds_pending_updates(monkeypatch, results, found):
    sent = []
    monkeypatch.setattr(ansible_callback, 'send', lambda data, messages=(): sent.append(data))
    monkeypatch.setattr(ansible_callback, 'context', SimpleNamespace(CLIARGS={}))
    plugin = ansible_callback.CallbackModule()
    plugin.v2_playbook_on_start(SimpleNamespace(_file_name='/srv/lab/one.yml'))
    named = SimpleNamespace(get_name=lambda: 'a')
    for data, args in results:
        plugin.v2_runner_on_ok(SimpleNamespace(_host=named, _task=SimpleNamespace(args=args), _result=data))
    plugin.v2_playbook_on_stats(Stats({'a': {'ok': 1}}))
    seen = sent[0]['hosts']['a'].get('updates')
    assert (seen and (seen['security'], seen['other'], seen['reboot'])) == found


class Stats:
    def __init__(self, hosts):
        self.processed = self.hosts = hosts

    def summarize(self, name):
        return {'ok': 0, 'failures': 0, 'unreachable': 0, 'changed': 0, 'skipped': 0, **self.hosts[name]}


def test_the_plugin_reports_each_playbook_of_a_command_and_never_breaks_it(monkeypatch):
    sent, warnings = [], []
    monkeypatch.setattr(ansible_callback, 'send', lambda data, messages=(): sent.append(data))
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

    def refuse(*_):
        raise OSError('down')
    monkeypatch.setattr(ansible_callback, 'send', refuse)
    plugin.v2_playbook_on_stats(Stats({'c': {'ok': 1}}))
    assert 'down' in warnings[0]


def test_only_an_admin_signed_in_can_dismiss_a_tools_card(site):
    from helpers import add_user, admin_session
    site.send(run({'web': host('failed', task='Install nginx')}))
    [card] = site.browser.get('/api/cards').json
    alice = add_user(site.app, admin_session(site.app), 'alice')['key']
    admin_key = key_for(site.app, 'admin')
    client = site.app.test_client(use_cookies=False)
    for who in (alice, admin_key):
        assert client.post(f'/api/automation/cards/{card["id"]}/dismiss', headers=bearer(who)).status_code == 403
    assert client.post(f'/api/automation/cards/{card["id"]}/review', headers=bearer(alice)).status_code == 200
    assert site.browser.post(f'/api/automation/cards/{card["id"]}/dismiss').status_code == 200
    # Lifting the suppression turns monitoring back on, so anyone may.
    assert client.post(f'/api/automation/cards/{card["id"]}/dismiss', headers=bearer(alice),
                       json={'dismissed': False}).status_code == 200


def test_the_plugin_sends_each_hosts_address(monkeypatch):
    sent = []
    monkeypatch.setattr(ansible_callback, 'send', lambda data, messages=(): sent.append(data))
    monkeypatch.setattr(ansible_callback, 'context', SimpleNamespace(CLIARGS={}))
    plugin = ansible_callback.CallbackModule()
    plugin.v2_playbook_on_start(SimpleNamespace(_file_name='/srv/lab/one.yml'))
    known = {'a': {'ansible_host': '10.0.0.7'}, 'b': {}, 'c': {'ansible_host': '{{ lookup("x") }}'}}
    variables = SimpleNamespace(get_vars=lambda play, host, include_hostvars: known[host.get_name()])
    plugin.v2_playbook_on_play_start(SimpleNamespace(get_variable_manager=lambda: variables))
    for name in 'abc':
        plugin.v2_runner_on_ok(SimpleNamespace(_host=SimpleNamespace(get_name=lambda n=name: n), _task=SimpleNamespace(args={}), _result={}))
    plugin.v2_playbook_on_stats(Stats({name: {'ok': 1} for name in 'abc'}))
    assert {name: entry.get('address') for name, entry in sent[0]['hosts'].items()} == {'a': '10.0.0.7', 'b': None, 'c': None}


def test_a_hosts_address_is_kept(site):
    assert site.send(run({'web': {**host(), 'address': ' 10.0.0.7 '}, 'db': host()})).status_code == 200
    hosts = site.system()['integration']['runs'][0]['hosts']
    assert hosts['web']['address'] == '10.0.0.7' and 'address' not in hosts['db']


def test_the_plugin_sends_to_every_homebase_once(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    folder = tmp_path / '.config/homebase/ansible.d'
    folder.mkdir(parents=True)
    (folder / 'test.json').write_text(json.dumps({'url': 'http://test', 'key': 'new'}))
    (folder / 'real.json').write_text(json.dumps({'url': 'http://real', 'key': 'real'}))
    (tmp_path / '.config/homebase/ansible.json').write_text(json.dumps({'url': 'http://test', 'key': 'old'}))
    got = []

    def post(settings, data):
        got.append(settings['key'])
        if settings['url'] == 'http://real':
            raise OSError('down')
        return {'name': 'x'}
    monkeypatch.setattr(ansible_callback, 'post', post)
    with pytest.raises(OSError, match='http://real: down'):
        ansible_callback.send({})
    assert sorted(got) == ['new', 'real']   # the old shared file lost to test's own one; real's failure stopped nothing


REPORT = 'proxmox/proxmox-report.yml'
TB = 10 ** 12


def proxmox(free=500, job_ok=True, **over):
    return {'guests': [{'vmid': 102, 'name': 'web-1', 'node': 'node-a', 'type': 'qemu', 'status': 'running',
                        'snapshots': {'lab-prepatch-20260101-120000': 1798260000}, 'last_backup': 1798200000},
                       {'vmid': 105, 'name': '', 'node': 'pve', 'type': 'lxc', 'status': 'running', 'snapshots': {}, 'last_backup': None}],
            'storage': [{'node': 'node-a', 'storage': 'local-lvm', 'total': 1000 * TB, 'used': (1000 - free) * TB, 'shared': False, 'active': True},
                        {'node': 'node-a', 'storage': 'nas', 'total': 10, 'used': 9, 'shared': True, 'active': True},
                        {'node': 'pve', 'storage': 'nas', 'total': 10, 'used': 9, 'shared': True, 'active': True},
                        {'node': 'pve', 'storage': 'usb', 'total': 10, 'used': 10, 'shared': False, 'active': False}],
            'backup_jobs': [{'node': 'node-a', 'ended': 1798200500, 'ok': job_ok, 'status': 'OK' if job_ok else 'job errors'}], **over}


def test_a_proxmox_report_is_shown_and_its_problems_are_cards(site):
    assert site.send(run({'localhost': host()}, playbook=REPORT, proxmox=proxmox(free=150, job_ok=False))).status_code == 200
    shown = site.system()['integration']['runs'][0]['proxmox']
    assert [g['vmid'] for g in shown['guests']] == [102, 105] and shown['guests'][0]['snapshots'] == {'lab-prepatch-20260101-120000': 1798260000}
    # shared storage once; an inactive one says nothing
    assert open_cards(site) == ['Proxmox storage local-lvm on node-a is almost full', 'Proxmox storage nas is almost full',
                                'The last backup job on node-a failed']
    site.send(run({'localhost': host()}, playbook=REPORT, proxmox={**proxmox(free=150), 'storage': []}))
    assert open_cards(site) == []


def test_a_failed_run_keeps_the_last_report(site):
    site.send(run({'localhost': host()}, playbook=REPORT, proxmox=proxmox()))
    site.send(run({'localhost': host('failed', task='Read guests and storage across the cluster')}, playbook=REPORT))
    assert site.system()['integration']['runs'][0]['proxmox']['guests'][0]['vmid'] == 102
    site.send(run({'localhost': host()}, playbook=REPORT))
    assert site.system()['integration']['runs'][0]['proxmox'] is None


@pytest.mark.parametrize('report', [[], {**proxmox(), 'guests': None}, proxmox(guests=[{'vmid': 1, 'type': 'vm', 'node': 'a', 'status': 'x', 'snapshots': {}}]),
                                    proxmox(storage=[{'node': 'a', 'storage': 'b', 'total': 1, 'used': 1, 'shared': 'no', 'active': True}]),
                                    proxmox(backup_jobs=[{'node': 'a', 'ended': -1, 'ok': True, 'status': 'OK'}])])
def test_a_bad_proxmox_report_is_refused(site, report):
    assert site.send(run({'localhost': host()}, playbook=REPORT, proxmox=report)).status_code == 400


def test_the_plugin_sends_the_proxmox_report_and_vmids(monkeypatch):
    sent = []
    monkeypatch.setattr(ansible_callback, 'send', lambda data, messages=(): sent.append(data))
    monkeypatch.setattr(ansible_callback, 'context', SimpleNamespace(CLIARGS={}))
    plugin = ansible_callback.CallbackModule()
    plugin.v2_playbook_on_start(SimpleNamespace(_file_name='/srv/lab/proxmox/proxmox-report.yml'))
    known = {'localhost': {}, 'pi': {'proxmox_vmid': '105'}}
    plugin.v2_playbook_on_play_start(SimpleNamespace(get_variable_manager=lambda: SimpleNamespace(
        get_vars=lambda play, host, include_hostvars: known[host.get_name()])))
    for name, data in (('localhost', {'ansible_facts': {'homebase_proxmox': {'guests': []}}}), ('pi', {})):
        plugin.v2_runner_on_ok(SimpleNamespace(_host=SimpleNamespace(get_name=lambda n=name: n), _task=SimpleNamespace(args={}), _result=data))
    plugin.v2_playbook_on_stats(Stats({'localhost': {'ok': 1}, 'pi': {'ok': 1}}))
    assert sent[0]['proxmox'] == {'guests': []} and sent[0]['hosts']['pi']['vmid'] == 105 and 'vmid' not in sent[0]['hosts']['localhost']


def test_snapshot_expiries_are_kept_and_old_reports_have_none(site):
    with_expiry = proxmox()
    with_expiry['guests'][0]['expires'] = {'lab-prepatch-20260101-120000': 1798864800}
    site.send(run({'localhost': host()}, playbook=REPORT, proxmox=with_expiry))
    guests = site.system()['integration']['runs'][0]['proxmox']['guests']
    assert guests[0]['expires'] == {'lab-prepatch-20260101-120000': 1798864800} and guests[1]['expires'] == {}
    bad = proxmox()
    bad['guests'][0]['expires'] = {'x': 'soon'}
    assert site.send(run({'localhost': host()}, playbook=REPORT, proxmox=bad)).status_code == 400
