"""A script or scheduled job that tells Homebase itself whether it worked."""
import subprocess
import threading
from datetime import datetime, timedelta, timezone

import pytest
from werkzeug.serving import make_server

from helpers import bearer, key_for, sign_in
from homebase import config, database
from homebase.common import sealed
from homebase.common.exchange import read_json, write
from homebase.features import automation, integrations

DAY = 1440


@pytest.fixture
def site(make_app, tmp_path):
    write(tmp_path / 'checks' / 'public.pem', sealed.public_key(sealed.new_private_key()))
    app = make_app(CHECKS_DIR=tmp_path / 'checks')
    browser = sign_in(app)

    class Site:
        def add(self, name='Nightly backup', every=DAY, **more):
            return browser.post('/api/integrations', json={'tool': 'script', 'name': name, 'every': every, 'owner': 1, **more})

        def key(self, number):
            self.setup = browser.post(f'/api/integrations/{number}/key').json['setup']
            return self.setup.split('Bearer ')[1].split('"')[0]

        def report(self, key, **data):
            return app.test_client().post('/api/integrations/report', json=data, headers=bearer(key))

        def system(self):
            return browser.get('/api/systems').json[0]

        def late(self, **ago):
            """What the worker does when the time is that much later. Homebase itself has run all along."""
            conn = database.connect(app.config['DATABASE_PATH'])
            now = datetime.now(timezone.utc)
            try:
                with app.app_context():
                    return automation.flag_silent(conn, now - timedelta(days=99), now + timedelta(**ago))
            finally:
                conn.close()
    found = Site()
    found.app, found.browser = app, browser
    return found


def test_it_reports_fails_and_works_again(site):
    number = site.add().json['id']
    key = site.key(number)
    assert site.report(key).json == {'name': 'Nightly backup nightly-backup'}   # only tests the key
    assert site.system()['state'] == 'waiting' and site.system()['integration']['connected'] is True
    assert site.report(key, exit_code=0).status_code == 200
    assert (site.system()['state'], site.system()['checks'][0]['facts']) == ('ok', [['Last run', 'Worked']])
    site.report(key, exit_code=3)
    [card] = site.browser.get('/api/cards').json
    assert card['title'] == '[Nightly backup] failed' and 'exit code 3' in card['description'] and site.system()['state'] == 'warning'
    site.report(key, exit_code=0)
    assert site.browser.get('/api/cards').json[0]['status'] == 'done' and site.system()['state'] == 'ok'
    assert read_json(config.CHECKS_DIR / 'jobs.json') == {}   # nothing for the checks container to look at


def test_one_that_stops_running_alerts(site):
    number = site.add().json['id']
    assert site.late(days=9) == 0   # not before its first report
    site.report(site.key(number), exit_code=0)
    assert site.late(hours=25) == 0 and site.late(hours=27) == 1
    assert site.system()['state'] == 'silent'


def test_how_often_it_should_run_applies_at_once(site):
    number = site.add().json['id']
    site.report(site.key(number), exit_code=0)

    def change(**data):
        assert site.browser.patch(f'/api/integrations/{number}', json=data).status_code == 200
    change(every=7 * DAY)
    assert site.late(days=5) == 0
    change(every=0)
    assert site.late(days=300) == 0
    change(paused=True)
    change(every=DAY)
    assert site.late(days=300) == 0
    change(paused=False)
    assert site.late(hours=25) == 0 and site.late(hours=27) == 1


def test_a_weekly_one_is_missed_although_homebase_restarts_often(site):
    site.report(site.key(site.add(every=7 * DAY).json['id']), exit_code=0)
    conn = database.connect(site.app.config['DATABASE_PATH'])
    now = datetime.now(timezone.utc) + timedelta(days=9)
    with site.app.app_context():
        assert automation.flag_silent(conn, now - timedelta(hours=20), now) == 0   # it may have reported while Homebase was off
        assert automation.flag_silent(conn, now - timedelta(hours=25), now) == 1
    conn.close()


@pytest.mark.parametrize('data', [{'name': ''}, {'name': '!!'}, {'name': 7}, {'every': -1}, {'every': 32 * DAY}, {'every': True}])
def test_what_it_needs(site, data):
    assert site.add(**data).status_code == 400
    assert site.add().status_code == 201 and site.add(name='nightly  BACKUP').status_code == 400   # the same one


def test_a_name_never_reaches_the_shell(site):
    number = site.add(name='$(reboot) `x` "; rm -rf ~ #').json['id']
    site.key(number)
    assert 'reboot-x-rm-rf' in site.setup and '$(reboot)' not in site.setup and '`x`' not in site.setup


@pytest.mark.parametrize('code', ['0', None, True, -1, 256, 1.5])
def test_a_bad_exit_code_is_refused(site, code):
    assert site.report(site.key(site.add().json['id']), exit_code=code).status_code == 400
    assert site.system()['state'] == 'waiting'


def test_each_key_only_does_its_own(site):
    number = site.add().json['id']
    key = site.key(number)
    client = site.app.test_client()
    run = {'playbook': 'site.yml', 'check': False, 'limited': False, 'seconds': 1, 'hosts': {'web': {'result': 'ok', 'changed': 0, 'task': ''}}}
    assert client.post('/api/integrations/runs', json=run, headers=bearer(key)).status_code == 403
    assert client.post('/api/integrations/requests/take', json={'jobs': []}, headers=bearer(key)).status_code == 403
    assert client.get('/api/cards', headers=bearer(key)).status_code == 403
    ansible = site.browser.post('/api/integrations', json={'tool': 'ansible', 'address': '10.0.0.5', 'owner': 1}).json['id']
    other = site.browser.post(f'/api/integrations/{ansible}/key').json['setup'].split('"key": "')[1].split('"')[0]
    assert site.report(other, exit_code=0).status_code == 403
    assert site.report(key_for(site.app, 'admin'), exit_code=0).status_code == 403
    assert site.browser.post('/api/integrations/test', json={'tool': 'script'}).status_code == 400
    site.browser.patch(f'/api/integrations/{number}', json={'paused': True})
    assert site.report(key, exit_code=1).status_code == 200 and site.browser.get('/api/cards').json == []   # paused: nobody is told
    site.browser.delete(f'/api/integrations/{number}')
    assert site.report(key, exit_code=0).status_code == 401


def test_the_pasted_command_in_a_real_shell(site, tmp_path):
    number = site.add().json['id']
    key = site.key(number)
    web = make_server('127.0.0.1', 0, site.app, threaded=True)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    env = {'HOME': str(tmp_path / 'my home'), 'PATH': '/usr/bin:/bin'}
    (tmp_path / 'my home').mkdir()

    def sh(*args):
        return subprocess.run(args, env=env, capture_output=True, text=True, timeout=60)
    try:
        installed = sh('sh', '-c', site.setup.replace('HOMEBASE_URL', f'http://127.0.0.1:{web.server_port}'))
        assert 'Connected to Homebase' in installed.stdout, installed.stderr
        command = installed.stdout.strip().split('command: ')[1]
        folder = tmp_path / 'my home/.config/homebase/scripts'
        assert command == str(folder / 'nightly-backup')
        assert [oct(p.stat().st_mode & 0o077) for p in folder.iterdir()] == ['0o0'] * 2   # nobody else reads the key
        assert key not in (folder / 'nightly-backup').read_text()   # so it isn't among curl's arguments
        good = sh(command, 'echo', 'two words')
        assert (good.returncode, good.stdout) == (0, 'two words\n') and site.system()['state'] == 'ok'
        assert sh(command, 'sh', '-c', 'exit 7').returncode == 7
        assert site.system()['checks'][0]['facts'] == [['Last run', 'Failed (exit code 7)']]
        assert sh(command).returncode == 0 and site.system()['state'] == 'ok'
    finally:
        web.shutdown()


def test_the_certificate_goes_with_it():
    from homebase.tools import script
    text = script.setup({'url': 'https://h', 'key': 'k', 'name': 'x', 'ca': ['-----BEGIN', 'abc', '-----END']})
    assert "cat > x.pem <<'END_OF_HOMEBASE'\n-----BEGIN\nabc\n-----END\nEND_OF_HOMEBASE\necho \"cacert = \\\"$PWD/x.pem\\\"\" >> x.curl\n" in text
