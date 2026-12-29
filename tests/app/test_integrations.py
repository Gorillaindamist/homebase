"""Integrations: connecting a tool, what the web app and the checks container hand each other, and its limits."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from helpers import activity_log, admin_session, sign_in
from homebase import config, database
from homebase.common import sealed
from homebase.features import integrations
from homebase.system import checks, scheduler
from homebase.tools import TOOLS, web

SECRET = 'correct horse battery'
GOOD = {'tool': 'pihole', 'address': '10.0.0.2', 'secret': SECRET, 'every': 5, 'owner': 1}


def found(fingerprint, severity='medium'):
    return {'fingerprint': fingerprint, 'title': f'{fingerprint} problem', 'severity': severity, 'description': ''}


class FakeTool:
    """Stands in for tools/pihole.py: says what it is told to, and remembers how it was called."""
    NAME, SOURCES, WILL, WONT, SECRET, SECRET_HELP = 'Pi-hole', ('pihole-dns', 'pihole'), (), (), '', ''
    RUNS, REPORTS, ADDRESS = None, None, 'host'

    def __init__(self):
        self.calls, self.findings, self.remembered = [], [], 0

    def run(self, address, secret, folder):
        self.calls.append((address, secret))
        if isinstance(self.findings, Exception):
            raise self.findings

        def remember():
            self.remembered += 1
        return {'pihole-dns': {'findings': self.findings, 'complete': True, 'facts': [['DNS', 'Answering']]}}, remember


@pytest.fixture
def tool(monkeypatch):
    fake = FakeTool()
    monkeypatch.setitem(TOOLS, 'pihole', fake)
    return fake


@pytest.fixture
def site(make_app, tool, tmp_path):
    """app, admin's browser, the container's runner, and a round of both sides."""
    app = make_app(CHECKS_DIR=tmp_path / 'checks')
    runner = checks.Runner(tmp_path / 'checks', tmp_path / 'keys')
    runner.round()
    worker = scheduler.Scheduler(app.config['DATABASE_PATH'], app=app)

    class Site:
        browser = sign_in(app)

        def go(self):
            runner.last_run.clear()
            worker.tick()
            runner.round()
            if runner.held:   # a new problem: the second look, a minute later
                runner.last_run.clear()
                runner.round()
            worker.tick()

        def systems(self):
            return self.browser.get('/api/systems').json
    site = Site()
    site.app, site.runner, site.worker, site.shared = app, runner, worker, tmp_path / 'checks'
    yield site
    worker.release()


def add(site, **over):
    response = site.browser.post('/api/integrations', json={**GOOD, **over})
    assert response.status_code == 201, response.json
    return response.json['id']


def everything_the_web_app_has(site):
    """The database, the log and the shared folder, as bytes."""
    files = [path for path in site.app.config['DATABASE_PATH'].parent.rglob('*')
             if path.is_file() and 'keys' not in path.parts]
    return b''.join(path.read_bytes() for path in files)


def test_a_connected_tool_is_checked_and_shown(site, tool):
    add(site)
    [system] = site.systems()
    assert (system['system'], system['address'], system['state']) == ('Pi-hole', '10.0.0.2', 'waiting')
    site.go()
    assert tool.calls == [('10.0.0.2', SECRET)] and tool.remembered == 1
    [system] = site.systems()
    assert system['state'] == 'ok' and system['checks'][0]['facts'] == [['DNS', 'Answering']]
    assert system['integration']['every'] == 5 and system['integration']['owner'] == 'admin'

    tool.findings = [found('dns', 'critical')]
    site.go()
    assert site.systems()[0]['state'] == 'critical'
    # The admin who connected it is told, so the card can't be their own.
    [item] = [i for i in site.browser.get('/api/notifications').json['items'] if i['kind'] == 'automation']
    assert item['actor'] == 'integrations'
    tool.findings = []
    site.go()
    assert site.systems()[0]['state'] == 'ok'   # closed by itself


def test_the_key_is_never_readable_again(site):
    new = add(site)
    site.go()
    site.browser.patch(f'/api/integrations/{new}', json={'secret': 'another ' + SECRET})
    assert SECRET.encode() not in everything_the_web_app_has(site)
    assert SECRET not in json.dumps([site.systems(), activity_log(site.app)])
    assert {e['action'] for e in activity_log(site.app, 'integration')} == {'integration.create', 'integration.update'}


def test_a_sealed_key_carries_its_own_address(site, tool):
    """Changing the address in the database or the job can't send the key elsewhere."""
    add(site)
    conn = database.connect(site.app.config['DATABASE_PATH'])
    conn.execute("UPDATE integrations SET address = '6.6.6.6'")
    conn.commit()
    conn.close()
    site.go()
    assert tool.calls == [('10.0.0.2', SECRET)]


def test_a_report_only_counts_for_its_own_integration(site):
    new = add(site)
    key = {'findings': [found('x')], 'complete': True, 'facts': []}
    site.browser.post('/api/automation/report', json={'source': 'ansible', 'findings': [found('keep me')]})
    for name, report in ((new, {'ansible': {**key, 'findings': []}, 'pihole': {**key, 'source': 'ansible', 'owner': 99}}),
                         (999, {'pihole': key})):
        checks.write(site.shared / 'reports' / f'{name}.json', {'reports': report})
    site.worker.tick()
    cards = {c['title']: (c['automation_source'], c['status']) for c in site.browser.get('/api/cards').json}
    assert cards == {'keep me problem': ('ansible', 'todo'), 'x problem': ('pihole 10.0.0.2', 'todo')}
    assert list((site.shared / 'reports').iterdir()) == []


@pytest.mark.parametrize('content', [b'', b'[]', b'{"reports": 5}', b'{"reports": {"pihole": {}}}', b'x' * 1_300_000,
                                     b'{"reports": {"pihole": {"findings": [{}], "complete": true, "facts": []}}}'])
def test_a_bad_report_is_an_error_and_not_healthy(site, content):
    new = add(site)
    checks.write(site.shared / 'reports' / f'{new}.json', content)
    site.worker.tick()
    [system] = site.systems()
    assert system['state'] == 'silent' and system['integration']['error']
    site.go()
    assert site.systems()[0]['state'] == 'ok'


def test_links_in_the_shared_folder_are_not_followed(site, tmp_path):
    new = add(site)
    secret = tmp_path / 'private.json'
    secret.write_text('{"error": "leaked"}')
    (site.shared / 'reports').mkdir(exist_ok=True)
    (site.shared / 'reports' / f'{new}.json').symlink_to(secret)
    site.worker.tick()
    assert 'leaked' not in site.systems()[0]['integration']['error'] and secret.exists()


def test_a_check_that_breaks_or_cant_open_its_key_says_so(site, tool):
    new = add(site)
    tool.findings = RuntimeError(SECRET)
    site.go()
    error = site.systems()[0]['integration']['error']
    assert 'RuntimeError' in error and SECRET not in error
    tool.findings = []
    site.runner.key = sealed.new_private_key()   # the keys volume was lost
    site.go()
    assert 'Enter the key again' in site.systems()[0]['integration']['error']
    checks.write(site.shared / 'public.pem', sealed.public_key(site.runner.key))
    site.browser.patch(f'/api/integrations/{new}', json={'secret': SECRET})
    site.go()
    assert site.systems()[0]['state'] == 'ok'


def test_no_report_is_lost_while_the_web_app_is_away(site, tool):
    new = add(site)
    site.worker.tick()
    site.runner.round()
    site.runner.last_run.clear()
    site.runner.round()
    assert len(tool.calls) == 1   # waits for the first report to be taken in
    site.worker.tick()
    site.runner.round()
    assert len(tool.calls) == 2 and (site.shared / 'reports' / f'{new}.json').exists()


def test_checks_run_as_often_as_asked_and_at_once_with_a_new_key(site, tool):
    new = add(site, every=60)
    for _ in range(3):
        site.worker.tick()
        site.runner.round()
    assert len(tool.calls) == 1
    site.browser.patch(f'/api/integrations/{new}', json={'secret': 'new'})
    site.runner.round()
    site.worker.tick()
    site.runner.round()
    assert tool.calls[1:] == [('10.0.0.2', 'new')]


def test_pause_and_resume(site, tool):
    new = add(site)
    site.go()
    assert site.browser.patch(f'/api/integrations/{new}', json={'paused': True}).status_code == 200
    site.go()
    assert len(tool.calls) == 1 and site.systems()[0]['state'] == 'paused'
    assert (site.runner.private / str(new)).is_dir()   # still remembers its devices
    conn = database.connect(site.app.config['DATABASE_PATH'])
    assert conn.execute('SELECT COUNT(*) FROM automation_sources').fetchone()[0] == 0   # no "stopped reporting" card
    conn.close()
    site.browser.patch(f'/api/integrations/{new}', json={'paused': False})
    site.go()
    assert site.systems()[0]['state'] == 'ok'


def test_remove_forgets_the_key_everywhere(site):
    new = add(site)
    site.go()
    assert (site.runner.private / str(new)).is_dir()
    assert site.browser.delete(f'/api/integrations/{new}').status_code == 204
    site.runner.round()
    assert site.systems() == [] and not (site.runner.private / str(new)).exists()
    assert json.loads((site.shared / 'jobs.json').read_text()) == {}
    assert site.browser.delete(f'/api/integrations/{new}').status_code == 404


def test_a_system_a_script_reports_can_be_deleted_too(site):
    add(site)
    report = {'source': 'nas', 'system': 'NAS', 'address': '10.0.0.7', 'expect_within': 5, 'findings': [found('x')]}
    site.browser.post('/api/automation/report', json=report)
    assert len(site.systems()) == 2
    assert site.browser.delete('/api/systems?system=NAS&address=10.0.0.7').status_code == 204
    assert [s['system'] for s in site.systems()] == ['Pi-hole'] and len(site.browser.get('/api/cards').json) == 1
    conn = database.connect(site.app.config['DATABASE_PATH'])
    assert conn.execute("SELECT COUNT(*) FROM automation_sources WHERE source = 'nas'").fetchone()[0] == 0
    conn.close()
    assert site.browser.delete('/api/systems?system=NAS&address=10.0.0.7').status_code == 404


def test_alerts_go_to_an_admin_when_the_owner_is_gone(site, tool):
    jamie = site.browser.post('/api/users', json={'username': 'jamie', 'password': 'a-secure-password', 'role': 'user'})
    add(site, owner=jamie.json['id'])
    site.browser.patch(f'/api/users/{jamie.json["id"]}', json={'active': False})
    tool.findings = [found('dns')]
    site.go()
    assert 'automation' in [i['kind'] for i in site.browser.get('/api/notifications').json['items']]


def test_trying_settings_saves_nothing(site, tool):
    tool.findings = [found('dns')]
    token = site.browser.post('/api/integrations/test', json=GOOD).json['token']
    assert site.browser.get(f'/api/integrations/test/{token}').json == {'waiting': True}
    site.runner.round()
    assert site.browser.get(f'/api/integrations/test/{token}').json == {
        'waiting': False, 'error': '', 'problems': ['dns problem'], 'facts': [['DNS', 'Answering']]}
    assert site.browser.get(f'/api/integrations/test/{token}').json == {'waiting': True}   # once
    assert site.systems() == [] and SECRET.encode() not in everything_the_web_app_has(site)
    assert site.browser.get('/api/integrations/test/jobs').json == {'waiting': True}


def test_without_the_container_it_says_so(site, monkeypatch, tmp_path):
    assert site.browser.get('/api/integrations/tools').json['running'] is True
    monkeypatch.setattr(config, 'CHECKS_DIR', tmp_path / 'none')
    assert site.browser.get('/api/integrations/tools').json['running'] is False
    for path in ('/api/integrations', '/api/integrations/test'):
        response = site.browser.post(path, json=GOOD)
        assert response.status_code == 409 and 'docker compose up' in response.json['error']
    assert site.worker.tick()['checks'] == 0


@pytest.mark.parametrize('change', [
    {'tool': 'x'}, {'tool': None}, {'address': ''}, {'address': 'http://10.0.0.2'}, {'address': '10.0.0.2:80'},
    {'address': '10.0.0.2/admin'}, {'address': 'a@b'}, {'address': 'a' * 64}, {'secret': 5}, {'secret': 'x' * 1001},
    {'name': 5}, {'name': 'x' * 41}, {'every': 0}, {'every': 1441}, {'every': True}, {'owner': 99}, {'owner': 'admin'}])
def test_bad_settings_are_refused(site, change):
    assert site.browser.post('/api/integrations', json={**GOOD, **change}).status_code == 400
    assert site.systems() == []


def test_one_integration_per_address(site):
    add(site)
    again = site.browser.post('/api/integrations', json=GOOD)
    assert again.status_code == 400 and 'already connected' in again.json['error']
    add(site, address='fd00::2')


def test_the_devices_of_a_network_are_listed(site):
    new = add(site)
    device = {'mac': 'b8:27:eb:11:22:33', 'name': 'n' * 300, 'ip': '10.0.0.5', 'vendor': '', 'dhcp': True, 'reserved': False}
    good = {'findings': [], 'complete': True, 'facts': []}
    path = site.shared / 'reports' / f'{new}.json'
    checks.write(path, {'reports': {'pihole': {**good, 'devices': [{**device, 'extra': 'x'}]}}})
    site.worker.tick()
    [listed] = site.systems()[0]['integration']['devices']
    assert listed == {**device, 'name': 'n' * 100}
    checks.write(path, {'reports': {'pihole': {**good, 'devices': [{'mac': 'x'}]}}})
    site.worker.tick()
    assert site.systems()[0]['integration']['error'] == 'Its last report was not valid.'
    assert site.systems()[0]['integration']['devices'] == [listed]


@pytest.mark.parametrize('address, stored', [
    ('10.0.0.9', '10.0.0.9'), ('10.0.0.9:08080', '10.0.0.9:8080'), ('NAS.lan:443', 'nas.lan:443'),
    ('[fd00:0::2]:80', '[fd00::2]:80'), ('fd00::2', 'fd00::2'),
    ('10.0.0.9:0', None), ('10.0.0.9:65536', None), ('10.0.0.9:', None), ('10.0.0.9:80/x', None), ('a@b:80', None),
    ('[10.0.0.9:80', None), (':80', None)])
def test_a_server_may_have_a_port(site, address, stored):
    response = site.browser.post('/api/integrations', json={**GOOD, 'tool': 'server', 'address': address})
    assert response.status_code == (201 if stored else 400), response.json
    assert [s['address'] for s in site.systems()] == ([stored] if stored else [])


@pytest.mark.parametrize('address, stored', [
    ('HTTP://NAS.lan:3000/Health', 'http://nas.lan:3000/Health'), ('https://10.0.0.9', 'https://10.0.0.9'),
    ('http://[fd00:0::2]:80/x', 'http://[fd00::2]:80/x'), ('http://[fd00::2]/', 'http://[fd00::2]/'), ('http://fd00::2', 'http://[fd00::2]'),
    ('10.0.0.9', None), ('ftp://10.0.0.9', None), ('file:///etc/passwd', None), ('http://', None), ('http://me:pw@10.0.0.9', None),
    ('http://10.0.0.9/?token=x', None), ('http://10.0.0.9/a b', None), ('http://10.0.0.9:0', None), ('http://[10.0.0.9', None),
    ('http://10.0.0.9/' + 'x' * 90, None), (7, None)])
def test_a_web_address(site, address, stored):
    response = site.browser.post('/api/integrations', json={**GOOD, 'tool': 'web', 'address': address})
    assert response.status_code == (201 if stored else 400), response.json
    assert [s['address'] for s in site.systems()] == ([stored] if stored else [])


def test_a_web_address_is_looked_at():
    class Pages(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/junk':
                self.wfile.write(b'SSH-2.0-nope\r\n')
                return
            self.send_response(302 if self.path == '/moved' else int(self.path[1:]))
            self.send_header('Location', '/500')
            self.end_headers()

        def log_message(self, *args):
            pass
    server = HTTPServer(('127.0.0.1', 0), Pages)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    at = f'http://127.0.0.1:{server.server_port}'

    def look(url):
        reports, _ = web.run(url, '', None)
        return reports['web']['facts'][0][1], [f['title'] for f in reports['web']['findings']]
    try:
        assert look(at + '/200') == ('Works (200)', []) and look(at + '/401') == ('Works (401)', [])
        assert look(at + '/404') == ('Error (404)', [f'[{at}/404] It answers with error 404'])
        assert look(at + '/moved')[0] == 'Error (500)'   # where it leads is what counts
        assert look(at + '/junk')[0] == 'No answer' and look(at.replace('http', 'https') + '/200')[0] == 'No answer'
    finally:
        server.shutdown()
        server.server_close()
    assert look(at + '/200') == ('No answer', [f'[{at}/200] There is no answer'])


def test_a_name_of_its_own(site, tool):
    """Shown instead of the tool's, also in alerts, and can be changed."""
    new = add(site, name='  kitchen   pi ')
    tool.findings = [{**found('dns', 'critical'), 'title': '[10.0.0.2] is down'}]
    site.go()
    assert [s['system'] for s in site.systems()] == ['kitchen pi']
    assert site.systems()[0]['findings'][0]['title'] == '[kitchen pi 10.0.0.2] is down'
    assert site.browser.patch(f'/api/integrations/{new}', json={'name': 'attic'}).status_code == 200
    assert [(s['system'], s['state']) for s in site.systems()] == [('attic', 'critical')]   # at once
    site.go()
    assert site.systems()[0]['findings'][0]['title'] == '[attic 10.0.0.2] is down'
    same = site.browser.post('/api/integrations', json={**GOOD, 'tool': 'server', 'name': 'Attic'})
    assert same.status_code == 400   # they would share one window
    add(site, tool='server', name='attic machine')
    assert len(site.systems()) == 2


def test_the_reporting_account_cannot_sign_in(site):
    add(site)
    conn = database.connect(site.app.config['DATABASE_PATH'])
    row = conn.execute('SELECT role FROM users WHERE username = ?', (integrations.ACCOUNT,)).fetchone()
    assert row['role'] == 'user' and conn.execute('SELECT COUNT(*) FROM api_keys').fetchone()[0] == 0
    conn.close()


def test_the_container_gets_no_secrets_of_homebase():
    compose = (config.BASE_DIR / 'docker-compose.yml').read_text()
    checks_service = compose.split('\n  checks:\n', 1)[1].split('\nnetworks:', 1)[0]
    assert 'env_file' not in checks_service and 'homebase-data' not in checks_service and 'ports' not in checks_service
    assert 'homebase-checks-keys' not in compose.split('\n  checks:\n', 1)[0]


def test_a_new_problem_gets_a_second_look_before_anyone_is_told(site, tool, monkeypatch):
    add(site)
    clock = [1000.0]
    monkeypatch.setattr(checks.time, 'monotonic', lambda: clock[0])

    def after(seconds, *findings):
        """What the Systems page says once this much later the tool has these problems."""
        clock[0] += seconds
        tool.findings = list(findings)
        before = len(tool.calls)
        site.worker.tick()
        site.runner.round()
        site.worker.tick()
        return len(tool.calls) - before, site.systems()[0]['state']

    dns, other = found('dns', 'critical'), found('other')
    assert after(0) == (1, 'ok')
    assert after(300, dns) == (1, 'ok') and tool.remembered == 1   # held back, also what it would remember
    assert after(30, dns) == (0, 'ok')
    assert after(30) == (1, 'ok') and site.browser.get('/api/cards').json == []   # a blip: nobody was told

    assert after(60) == (0, 'ok')                  # back to every 5 minutes
    assert after(240, dns) == (1, 'ok')
    assert after(60, dns) == (1, 'critical')
    assert after(300, dns) == (1, 'critical')      # already known: reported at once
    assert after(300, dns, other) == (1, 'critical') and len(site.systems()[0]['findings']) == 1
    assert after(60, dns, other) == (1, 'critical') and len(site.systems()[0]['findings']) == 2
    assert after(300) == (1, 'ok')                 # fixed: no need to look twice
