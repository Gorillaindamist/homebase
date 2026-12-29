"""Jobs an admin asks a connected Ansible server to run: only what its checker offers, one at a time."""
import pytest

from helpers import PASSWORD, activity_log, add_user, admin_session, bearer, key_for, sign_in
from test_playbooks import REPORT, host, proxmox, run, site  # noqa: F401  (the fixture)

CATALOG = [{'name': 'snapshot-preview', 'label': 'Snapshot preview', 'runs': True,
            'inputs': [{'name': 'vmid', 'label': 'Guest', 'values': ['100', '102']}]},
           {'name': 'patch-preview', 'label': 'Patching preview', 'runs': False,
            'inputs': [{'name': 'target', 'label': 'Servers', 'values': ['web', 'all']}]}]


def take(site, catalog=CATALOG, key=None):
    return site.app.test_client().post('/api/integrations/requests/take', json={'jobs': catalog}, headers=bearer(key or site.key))


def finish(site, request_id, code=0, key=None):
    return site.app.test_client().post(f'/api/integrations/requests/{request_id}/finish', json={'exit_code': code},
                                       headers=bearer(key or site.key))


def ask(site, job='snapshot-preview', **inputs):
    return site.browser.post(f'/api/integrations/{site.id}/requests', json={'job': job, 'inputs': inputs or {'vmid': '102'}})


def requests(site):
    return [(r['label'], r['inputs'], r['status']) for r in site.system()['integration']['requests']]


def test_a_preview_goes_from_asked_to_taken_to_done_with_its_messages(site):
    assert ask(site).status_code == 400   # nothing offered yet: the checker hasn't asked
    assert take(site).json == {'request': None}
    shown = site.system()['integration']
    assert shown['jobs'] == CATALOG and shown['asked_at']
    made = ask(site)
    assert made.status_code == 201 and requests(site) == [('Snapshot preview', {'vmid': '102'}, 'waiting')]
    taken = take(site).json['request']
    assert taken == {'id': made.json['id'], 'job': 'snapshot-preview', 'inputs': {'vmid': '102'}, 'run': False}
    assert take(site).json == {'request': None}   # one at a time: it's running now
    sent = run({'localhost': host()}, playbook='proxmox/proxmox-snapshots.yml', check=True, request=taken['id'],
               messages=[{'task': 'Show target and proposed action', 'message': '{"can_create_snapshot": true}'}])
    assert site.send(sent).status_code == 200
    assert finish(site, taken['id']).status_code == 200
    done = site.system()['integration']['requests'][0]
    assert (done['status'], done['exit_code'], done['hosts']['localhost']['result']) == ('done', 0, 'ok')
    assert done['messages'] == [{'task': 'Show target and proposed action', 'message': '{"can_create_snapshot": true}'}]
    assert finish(site, taken['id']).status_code == 404   # only once


def test_only_jobs_and_values_the_server_offers(site):
    take(site)
    assert ask(site, 'reboot-everything', vmid='102').status_code == 400
    assert ask(site, vmid='999').status_code == 400
    assert ask(site, vmid='102', extra='--become').status_code == 400
    assert site.browser.post(f'/api/integrations/{site.id}/requests', json={'job': 'snapshot-preview', 'inputs': {}}).status_code == 400
    assert ask(site, 'patch-preview', target='all').status_code == 201


@pytest.mark.parametrize('catalog', [None, [{'name': 'Bad Name', 'label': 'x', 'inputs': []}],
                                     [{'name': 'a', 'label': 'x', 'inputs': [{'name': 'v', 'label': 'V', 'values': []}]}],
                                     [CATALOG[0], CATALOG[0]]])
def test_a_bad_catalog_is_refused(site, catalog):
    assert take(site, catalog).status_code == 400


def test_a_waiting_request_can_be_cancelled_but_not_a_taken_one(site):
    take(site)
    first, second = ask(site).json['id'], ask(site, vmid='100').json['id']
    assert site.browser.delete(f'/api/integrations/{site.id}/requests/{second}').status_code == 204
    assert take(site).json['request']['id'] == first
    assert site.browser.delete(f'/api/integrations/{site.id}/requests/{first}').status_code == 409
    assert take(site).json == {'request': None}   # the cancelled one is never handed out
    assert [status for _, _, status in requests(site)] == ['cancelled', 'running']


def test_a_failed_job_says_so(site):
    take(site)
    ask(site)
    taken = take(site).json['request']
    assert finish(site, taken['id'], 2).status_code == 200
    assert requests(site)[0][2] == 'failed' and site.system()['integration']['requests'][0]['exit_code'] == 2


def test_only_the_servers_own_key_takes_and_finishes_and_no_key_asks(site):
    take(site)
    request_id = ask(site).json['id']
    other = key_for(site.app, 'admin')
    assert take(site, key=other).status_code == 403
    assert site.app.test_client().post(f'/api/integrations/{site.id}/requests', json={'job': 'snapshot-preview', 'inputs': {'vmid': '102'}},
                                       headers=bearer(other)).status_code == 403
    take(site)
    assert finish(site, request_id, key=other).status_code == 403


@pytest.fixture
def olivia(site):
    """A regular user who also has Automation, signed in."""
    made = site.browser.post('/api/users', json={'username': 'olivia', 'password': PASSWORD, 'role': 'user', 'automation': True})
    assert made.status_code == 201, made.json
    browser = sign_in(site.app, 'olivia', PASSWORD)
    browser.id = made.json['id']
    return browser


def test_automation_asks_sees_and_cancels_but_sees_only_the_jobs(site, olivia):
    take(site)
    site.send(run({'secret-host': host()}))
    asked = ask(site).json['id']   # by the admin
    mine = olivia.post(f'/api/integrations/{site.id}/requests', json={'job': 'snapshot-preview', 'inputs': {'vmid': '100'}})
    assert mine.status_code == 201
    assert activity_log(site.app, 'integration.request')[-1]['user'] == 'olivia'
    answer = olivia.get('/api/systems')
    system, = answer.json
    assert set(system['integration']) == {'id', 'tool', 'name', 'jobs', 'asked_at', 'guests', 'requests'}
    assert (system['checks'], system['findings']) == ([], []) and 'secret-host' not in answer.text
    assert system['integration']['jobs'] == CATALOG
    assert [r['asked_by'] for r in system['integration']['requests']] == ['olivia', 'admin']
    assert olivia.delete(f'/api/integrations/{site.id}/requests/{asked}').status_code == 204


def test_automation_sees_no_other_tool(site, olivia):
    site.browser.post('/api/integrations', json={'tool': 'server', 'address': '10.0.0.9', 'owner': 1})
    assert len(site.browser.get('/api/systems').json) == 2
    assert [s['integration']['tool'] for s in olivia.get('/api/systems').json] == ['ansible']


def test_automation_is_on_top_of_the_role(site, olivia):
    path = f'/api/users/{olivia.id}'
    me = olivia.get('/api/auth/me').json['user']
    assert (me['role'], me['automation']) == ('user', 1)
    assert olivia.post('/api/cards', json={'title': 'Hers', 'status': 'todo'}).status_code == 201   # still a user
    changed = site.browser.patch(path, json={'role': 'admin'}).json   # the role changes, Automation stays
    assert (changed['role'], changed['automation']) == ('admin', 1)
    assert site.browser.patch(path, json={'role': 'dashboard'}).status_code == 400
    assert site.browser.patch(path, json={'automation': 'yes'}).status_code == 400
    site.browser.patch(path, json={'automation': False})
    assert activity_log(site.app, 'user.update')[-1]['changes'] == {'automation': [1, 0]}


def test_automation_is_never_an_account_with_api_keys(site, olivia):
    admin = admin_session(site.app)
    claude = add_user(site.app, admin, 'claude')   # with a key, like every AI's account
    refused = site.browser.patch(f"/api/users/{claude['id']}", json={'automation': True})
    assert refused.status_code == 400 and 'API keys' in refused.json['error']
    key = {'name': 'k', 'permissions': ['read']}
    assert site.browser.post(f'/api/users/{olivia.id}/api-keys', json=key).status_code == 400
    result = site.app.test_cli_runner().invoke(args=['create-api-key', 'olivia'])
    assert result.exit_code == 1 and 'never an AI' in result.output
    assert site.browser.patch(f'/api/users/{olivia.id}', json={'automation': False}).status_code == 200   # an admin takes it back
    assert olivia.get('/api/systems').status_code == 403   # at once, still signed in
    assert site.browser.post(f'/api/users/{olivia.id}/api-keys', json=key).status_code == 201


def previewed(site, job='snapshot-preview', **inputs):
    """A preview that worked: its id."""
    take(site)
    request_id = ask(site, job, **inputs).json['id']
    assert take(site).json['request']['id'] == request_id
    site.send(run({'localhost': host()}, check=True, request=request_id))
    finish(site, request_id)
    return request_id


def approve(site, request_id, browser=None):
    return (browser or site.browser).post(f'/api/integrations/{site.id}/requests/{request_id}/approve')


def age(site, hours, *columns):
    """Make every request that much older."""
    from datetime import datetime, timedelta, timezone
    from homebase import database
    from homebase.common.clock import iso
    conn = database.connect(site.app.config['DATABASE_PATH'])
    for column in columns:
        conn.execute(f'UPDATE integration_requests SET {column} = ?', (iso(datetime.now(timezone.utc) - timedelta(hours=hours)),))
    conn.commit()
    conn.close()


def test_an_approved_preview_runs_for_real_once_with_the_same_values(site, olivia):
    preview = previewed(site, vmid='102')
    assert site.system()['integration']['requests'][0]['can_approve'] is True
    made = approve(site, preview, olivia)
    assert made.status_code == 201
    assert approve(site, preview).status_code == 409   # once
    assert take(site).json['request'] == {'id': made.json['id'], 'job': 'snapshot-preview', 'inputs': {'vmid': '102'}, 'run': True}
    site.send(run({'localhost': host(changed=1)}, request=made.json['id']))
    finish(site, made.json['id'])
    real, asked = site.system()['integration']['requests']
    assert (real['status'], real['preview_id'], real['asked_by'], real['can_approve']) == ('done', preview, 'olivia', False)
    assert asked['can_approve'] is False
    assert approve(site, made.json['id']).status_code == 409   # a real run is not a preview
    assert [e['action'] for e in activity_log(site.app, 'integration.request')][-3:] == [
        'integration.request.approve', 'integration.request.take', 'integration.request.finish']


def test_what_cant_be_approved(site):
    take(site)
    waiting = ask(site).json['id']
    assert approve(site, waiting).status_code == 409
    take(site)
    finish(site, waiting)   # worked, but no result came: nobody has seen what it would do
    assert approve(site, waiting).status_code == 409
    assert approve(site, previewed(site, 'patch-preview', target='web')).status_code == 409   # previews only
    assert approve(site, 999).status_code == 404
    old = previewed(site)
    age(site, 2, 'finished_at')
    assert approve(site, old).status_code == 409
    gone = previewed(site)
    take(site, [CATALOG[1]])   # taken out of jobs.json since
    assert approve(site, gone).status_code == 409
    assert take(site).json == {'request': None}


def test_jobs_come_with_the_guests_names(site, olivia):
    take(site)
    assert site.system()['integration']['guests'] == {}   # no Proxmox report yet
    other = {**proxmox()['guests'][0], 'vmid': 200, 'name': 'private'}
    unnamed = {'vmid': 105, 'type': 'lxc', 'node': 'node-a', 'status': 'running', 'snapshots': {}}
    site.send(run({'localhost': host()}, playbook=REPORT, proxmox=proxmox(guests=[proxmox()['guests'][0], unnamed, other])))
    assert site.system()['integration']['guests'] == {'102': 'web-1', '200': 'private'}
    assert olivia.get('/api/systems').json[0]['integration']['guests'] == {'102': 'web-1'}   # only those a job offers


def test_old_scripts_on_the_server_are_noticed(site, olivia):
    from homebase.tools.ansible_callback import VERSION

    def old(**sent):
        assert site.app.test_client().post('/api/integrations/requests/take', json={'jobs': CATALOG, **sent},
                                           headers=bearer(site.key)).status_code == 200
        return site.system()['integration']['scripts_old']
    assert site.system()['integration']['scripts_old'] is False   # never asked: nothing to say yet
    assert old() is True   # from before versions
    assert old(version=VERSION - 1) is True
    assert old(version=VERSION) is False
    assert old(version=VERSION + 1) is False   # shared with a newer Homebase
    assert 'scripts_old' not in olivia.get('/api/systems').json[0]['integration']   # only an admin can fix it
    assert site.app.test_client().post('/api/integrations/requests/take', json={'jobs': CATALOG, 'version': 'x'},
                                       headers=bearer(site.key)).status_code == 400


def test_a_changed_script_gets_a_new_version():
    """Changed either file? Raise VERSION in ansible_callback.py if it does something new, then put the new hash here."""
    import hashlib
    from pathlib import Path
    from homebase.tools import ansible_callback
    tools = Path(ansible_callback.__file__).parent
    found = hashlib.sha256(b''.join((tools / name).read_bytes() for name in ('ansible_callback.py', 'ansible_jobs.py', 'playbooks/check-updates.yml', 'playbooks/maintain.yml'))).hexdigest()
    assert (ansible_callback.VERSION, found[:16]) == (4, 'd2d605e0fc55a1bf')


def test_the_setup_script_never_puts_older_scripts_over_newer_ones(site, tmp_path):
    import subprocess
    plugin = tmp_path / '.ansible/plugins/callback/homebase.py'
    checker = tmp_path / '.config/homebase/homebase-jobs.py'

    def install():   # its last line can't reach Homebase here; the files are what counts
        return subprocess.run(['bash', '-c', site.setup.replace('HOMEBASE_URL', 'http://127.0.0.1:1')], capture_output=True, text=True,
                              env={'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}, timeout=30).stdout
    install()
    shipped = plugin.read_text()
    plugin.write_text('# before versions\n')
    install()
    assert plugin.read_text() == shipped
    from homebase.tools.ansible_callback import VERSION
    newer = shipped.replace(f'\nVERSION = {VERSION}\n', '\nVERSION = 99\n')
    assert newer != shipped
    plugin.write_text(newer)
    checker.write_text('# newer\n')
    (tmp_path / '.config/homebase/ansible.d/127.0.0.1-1.json').unlink()
    assert 'newer Homebase' in install()
    assert plugin.read_text() == newer and checker.read_text() == '# newer\n'
    assert (tmp_path / '.config/homebase/ansible.d/127.0.0.1-1.json').exists()   # its own settings all the same


def test_a_running_job_tells_its_steps(site):
    def step(request_id, name, key=None):
        return site.app.test_client().post(f'/api/integrations/requests/{request_id}/progress', json={'step': name},
                                           headers=bearer(key or site.key)).status_code
    take(site)
    request_id = ask(site).json['id']
    assert step(request_id, 'Snapshot') == 404   # not running yet
    take(site)
    assert (step(request_id, 'Snapshot'), step(request_id, 'Install updates'), step(request_id, '')) == (200, 200, 400)
    assert step(request_id, 'Mine', key_for(site.app, 'admin')) == 403
    assert [s['step'] for s in site.system()['integration']['requests'][0]['steps']] == ['Snapshot', 'Install updates']
    finish(site, request_id)
    assert step(request_id, 'Late') == 404


def test_a_result_waits_for_a_homebase_that_is_restarting(monkeypatch):
    import io
    import urllib.error
    from homebase.tools import ansible_callback as plugin
    waited, answers = [], []

    def post(settings, data, path):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(plugin, 'post', post)
    monkeypatch.setattr(plugin.time, 'sleep', waited.append)
    error = lambda code: urllib.error.HTTPError('u', code, 'x', {}, io.BytesIO())
    answers[:] = [ConnectionRefusedError(), error(502), {'id': 1}]
    assert plugin.post_patiently({}, {}, '/x') == {'id': 1} and waited == [5, 10]
    answers[:] = [error(404), {'id': 1}]
    with pytest.raises(urllib.error.HTTPError):   # refused: asking again won't help
        plugin.post_patiently({}, {}, '/x')
    answers[:] = [ConnectionRefusedError()] * (len(plugin.WAITS) + 1)
    with pytest.raises(OSError):
        plugin.post_patiently({}, {}, '/x')


def test_a_cancelled_run_can_be_approved_again(site):
    preview = previewed(site)
    first = approve(site, preview).json['id']
    assert site.browser.delete(f'/api/integrations/{site.id}/requests/{first}').status_code == 204
    assert approve(site, preview).status_code == 201


@pytest.mark.parametrize('why', ['too old', 'no longer allowed', 'approver lost Automation', 'approver deactivated'])
def test_an_approved_run_that_must_not_start_any_more_never_does(site, olivia, why):
    made = approve(site, previewed(site), olivia).json['id']
    catalog = CATALOG
    if why == 'too old':   # the Ansible server was off
        age(site, 2, 'asked_at')
    elif why == 'no longer allowed':
        catalog = [{**CATALOG[0], 'runs': False}]
    else:
        site.browser.patch(f'/api/users/{olivia.id}', json={'automation': False} if 'lost' in why else {'active': False})
    assert take(site, catalog).json == {'request': None}
    request = site.system()['integration']['requests'][0]
    assert (request['id'], request['status'], request['exit_code'], request['taken_at']) == (made, 'failed', -1, None)


FLEET = [{'name': 'maintain', 'label': 'Maintain', 'runs': True,
          'inputs': [{'name': 'target', 'label': 'Server', 'values': ['web', 'db', 'dns1']}]}]


def batches(site, path='', browser=None, **data):
    return (browser or site.browser).post(f'/api/integrations/{site.id}/batches{path}', json=data)


def work(site, code=0, catalog=FLEET):
    """The checker takes the next request and ends it: (server, for real), or None."""
    taken = take(site, catalog).json['request']
    if taken is None:
        return None
    site.send(run({'localhost': host()}, check=not taken['run'], request=taken['id']))
    finish(site, taken['id'], code)
    return taken['inputs']['target'], taken['run']


def fleet(site, *codes):
    """A batch of previews for db, web and dns1, each ended with its code: its id."""
    take(site, FLEET)
    made = batches(site, job='maintain', inputs=[{'target': name} for name in ('db', 'web', 'dns1')])
    assert made.status_code == 201
    for code in codes:
        work(site, code)
    return made.json['batch']


def statuses(site, real=True):
    return {r['inputs']['target']: r['status'] for r in site.system()['integration']['requests'] if bool(r['preview_id']) is real}


def test_homebases_own_server_goes_last(site, monkeypatch):
    from homebase.features import integrations
    known = {}

    def look_up(name, _port):
        if name not in known:
            raise OSError
        return [(None, None, None, '', (known[name], 0))]
    monkeypatch.setattr(integrations.socket, 'getaddrinfo', look_up)
    site.app.test_client().post('/api/integrations/requests/take', headers=bearer(site.key), json={
        'jobs': FLEET, 'version': 4, 'hosts': {'web': '10.0.0.7', 'db': '10.0.0.8', 'dns1': '10.0.0.9'}})
    inputs = [{'target': name} for name in ('db', 'web', 'dns1')]

    def order():
        assert batches(site, job='maintain', inputs=inputs).status_code == 201
        return [r['inputs']['target'] for r in site.system()['integration']['requests'][2::-1]]
    assert order() == ['db', 'web', 'dns1']   # opened at a name nobody knows
    known['localhost'] = '10.0.0.8'           # the test browser's address
    assert order() == ['web', 'dns1', 'db']


def test_a_batch_runs_in_order_after_one_approval(site, olivia):
    batch = fleet(site, 0, 0)
    assert batches(site, f'/{batch}/approve').status_code == 409   # dns1's preview isn't there yet
    assert work(site) == ('dns1', False)
    assert batches(site, f'/{batch}/approve', olivia).status_code == 201
    assert batches(site, f'/{batch}/approve').status_code == 409   # once
    assert [work(site) for _ in range(4)] == [('db', True), ('web', True), ('dns1', True), None]
    assert set(statuses(site).values()) == {'done'}


def test_a_batch_stops_at_the_first_failure_and_the_rest_can_be_approved_again(site):
    batch = fleet(site, 0, 0, 0)
    batches(site, f'/{batch}/approve')
    assert work(site, code=2) == ('db', True)
    assert statuses(site) == {'db': 'failed', 'web': 'cancelled', 'dns1': 'cancelled'}
    assert take(site, FLEET).json == {'request': None}
    assert batches(site, f'/{batch}/approve').status_code == 201
    assert [work(site) for _ in range(3)] == [('web', True), ('dns1', True), None]   # not db again


def test_a_failed_preview_is_left_out_of_the_batch(site):
    batch = fleet(site, 0, 4, 0)
    assert batches(site, f'/{batch}/approve').status_code == 201
    assert [work(site) for _ in range(3)] == [('db', True), ('dns1', True), None]


def test_a_batch_waits_for_a_result_that_is_still_on_its_way(site):
    batches(site, f'/{fleet(site, 0, 0, 0)}/approve')
    assert take(site, FLEET).json['request']['inputs'] == {'target': 'db'}
    assert take(site, FLEET).json == {'request': None}   # db never said how it went
    age(site, 2, 'taken_at')
    assert take(site, FLEET).json == {'request': None}
    assert statuses(site) == {'db': 'failed', 'web': 'cancelled', 'dns1': 'cancelled'}


def test_a_long_batch_goes_on_but_not_after_the_server_was_away(site):
    batches(site, f'/{fleet(site, 0, 0, 0)}/approve')
    assert work(site) == ('db', True)
    age(site, 2, 'asked_at')   # approved long ago, but db ended just now
    assert work(site) == ('web', True)
    age(site, 2, 'asked_at', 'finished_at')
    assert work(site) is None
    assert statuses(site)['dns1'] == 'failed'


def test_the_rest_of_a_batch_can_be_cancelled(site):
    batch = fleet(site, 0)
    url = f'/api/integrations/{site.id}/batches/{batch}'
    assert site.browser.delete(url).status_code == 204
    assert statuses(site, real=False) == {'db': 'done', 'web': 'cancelled', 'dns1': 'cancelled'}
    assert site.browser.delete(url).status_code == 409


@pytest.mark.parametrize('inputs', [None, {}, [], [{'target': 'other'}], [{'target': 'web'}, {'target': 'web'}], ['web'],
                                    [{'target': 'web'}, {}], [{'target': 'web'}] * 26])
def test_a_bad_batch_asks_for_nothing(site, inputs):
    take(site, FLEET)
    assert batches(site, job='maintain', inputs=inputs).status_code == 400
    assert batches(site, job=['maintain'], inputs=[{'target': 'web'}]).status_code == 400
    assert requests(site) == []


def test_who_may_use_batches(site):
    batch = fleet(site, 0, 0, 0)
    assert batches(site, '/999/approve').status_code == 404
    assert site.browser.delete(f'/api/integrations/{site.id}/batches/999').status_code == 404
    assert site.browser.post('/api/users', json={'username': 'jamie', 'password': PASSWORD, 'role': 'user'}).status_code == 201
    jamie = sign_in(site.app, 'jamie', PASSWORD)
    assert batches(site, f'/{batch}/approve', jamie).status_code == 403
    assert batches(site, '', jamie, job='maintain', inputs=[{'target': 'web'}]).status_code == 403
    assert jamie.delete(f'/api/integrations/{site.id}/batches/{batch}').status_code == 403
    client = site.app.test_client()
    assert client.post(f'/api/integrations/{site.id}/batches/{batch}/approve', headers=bearer(site.key)).status_code == 403


def test_a_run_with_someone_elses_request_id_changes_nothing(site):
    take(site)
    ask(site)
    site.send(run({'localhost': host()}, request=12345, messages=[{'task': 't', 'message': 'm'}]))
    assert site.system()['integration']['requests'][0]['messages'] == []   # still waiting, and 12345 isn't one
    assert site.send(run({'localhost': host()}, request='1')).status_code == 400


def test_job_values_can_come_from_the_inventory(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    from homebase.tools import ansible_jobs as checker
    inventory = {'_meta': {'hostvars': {'web-1': {'proxmox_vmid': 101, 'secret': 'x', 'ansible_host': '10.0.0.7'}, 'web-2': {'ansible_host': '{{ ip }}'}}},
                 'all': {'children': ['ungrouped', 'servers']}, 'servers': {'children': ['web', 'also']},
                 'web': {'hosts': ['web-1', 'web-2']}, 'also': {'hosts': ['web-1']}}
    asked = []
    monkeypatch.setattr(checker.subprocess, 'run', lambda args, **more: asked.append((args, more['cwd'])) or SimpleNamespace(stdout=json.dumps(inventory)))
    monkeypatch.setattr(checker, 'JOBS', str(tmp_path / 'jobs.json'))

    def offered(*values, **settings):
        jobs = [{'name': f'job{n}', 'label': 'Job', 'playbook': 'p.yml', 'inputs': [{'name': 'v', 'label': 'V', 'values': v}]} for n, v in enumerate(values)]
        (tmp_path / 'jobs.json').write_text(json.dumps({'project': '/lab', 'jobs': jobs, **settings}))
        return {job['name']: job['inputs'][0]['values'] for job in checker.catalog(checker.allowed()[1])}
    assert offered(['a', 1]) == {'job0': ['a', '1']}
    assert checker.allowed()[2] == {'web-1': '10.0.0.7'}   # only plain addresses, and nothing else about a host
    asked.clear()
    assert offered({'group': 'servers'}, {'group': 'servers', 'var': 'proxmox_vmid'}, {'group': 'none'}) == {'job0': ['web-1', 'web-2'], 'job1': ['101']}
    assert asked == [(['ansible-inventory', '--list'], '/lab')]   # once, by the project's ansible.cfg
    offered({'group': 'web'}, inventory='hosts.ini')
    assert asked[-1][0][2:] == ['-i', '/lab/hosts.ini']
    project, jobs, _ = checker.allowed()
    assert '--extra-vars' in checker.command(project, jobs['job0'], {'v': 'web-2'})
    with pytest.raises(ValueError):
        checker.command(project, jobs['job0'], {'v': 'db-1'})

    def broken(*args, **more):
        raise FileNotFoundError('ansible-inventory')
    monkeypatch.setattr(checker.subprocess, 'run', broken)
    assert offered(['a']) == {'job0': ['a']} and checker.allowed()[2] == {}   # a plain list works without an inventory
    with pytest.raises(FileNotFoundError):
        offered({'group': 'web'})


def test_the_checker_runs_only_what_its_file_allows(site, tmp_path):
    """The real setup script and checker in a real shell, a fake ansible-playbook, the real app."""
    import json
    import subprocess
    import threading
    from werkzeug.serving import make_server

    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'ansible-playbook').write_text('#!/bin/sh\nprintf "%s\\n" "$HOMEBASE_REQUEST" "$@" > "$HOME/ran"\n')
    (bin_dir / 'ansible-playbook').chmod(0o755)
    env = {'HOME': str(tmp_path), 'PATH': f'{bin_dir}:/usr/bin:/bin'}
    web = make_server('127.0.0.1', 0, site.app, threaded=True)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{web.server_port}'
    try:
        subprocess.run(['bash', '-c', site.setup.replace('HOMEBASE_URL', url)], env=env, check=True, capture_output=True, timeout=30)
        jobs = {'project': str(tmp_path), 'inventory': 'hosts.ini', 'jobs': [{'name': 'snapshot-preview', 'label': 'Snapshot preview', 'playbook': 'snap.yml', 'run': {'create': True},
                'inputs': [{'name': 'vmid', 'label': 'Guest', 'values': [100, '102 delete=true']}]},
                {'name': 'patch-preview', 'label': 'Patching preview', 'playbook': 'up.yml',
                 'inputs': [{'name': 'limit', 'label': 'Servers', 'values': ['web'], 'limit': True}]}]}
        (tmp_path / '.config/homebase/jobs.json').write_text(json.dumps(jobs))

        def visit():
            return subprocess.run(['python3', str(tmp_path / '.config/homebase/homebase-jobs.py')], env=env,
                                  capture_output=True, text=True, timeout=30)
        # An older Homebase without jobs, also set up here, is skipped without an error.
        old = make_server('127.0.0.1', 0, lambda environ, start: (start('404 Not Found', []), [b''])[1])
        threading.Thread(target=old.serve_forever, daemon=True).start()
        (tmp_path / '.config/homebase/ansible.d/old.json').write_text(json.dumps({'url': f'http://127.0.0.1:{old.server_port}', 'key': 'k', 'ca': []}))
        done = visit()
        assert done.returncode == 0 and not (tmp_path / 'ran').exists(), done.stderr   # nothing asked yet
        old.shutdown()
        (tmp_path / '.config/homebase/ansible.d/old.json').unlink()
        assert [j['name'] for j in site.system()['integration']['jobs']] == ['snapshot-preview', 'patch-preview']
        request_id = ask(site, vmid='102 delete=true').json['id']
        assert visit().returncode == 0
        ran = (tmp_path / 'ran').read_text().splitlines()
        assert ran == [f'{url} {request_id}', '--check', str(tmp_path / 'snap.yml'), '-i', str(tmp_path / 'hosts.ini'),
                       '--extra-vars', '{"vmid": "102 delete=true"}']
        # Only for real once approved: no --check, and the variables "run" lists.
        site.send(run({'localhost': host()}, check=True))
        import sqlite3
        conn = sqlite3.connect(site.app.config['DATABASE_PATH'])   # the fake ansible-playbook sends no result
        conn.execute("UPDATE integration_requests SET hosts = '{\"localhost\": {\"result\": \"ok\", \"changed\": 0, \"task\": \"\"}}'")
        conn.commit()
        conn.close()
        real = approve(site, request_id).json['id']
        assert visit().returncode == 0
        assert (tmp_path / 'ran').read_text().splitlines() == [
            f'{url} {real}', str(tmp_path / 'snap.yml'), '-i', str(tmp_path / 'hosts.ini'), '--extra-vars', '{"vmid": "102 delete=true", "create": true}']
        ask(site, 'patch-preview', limit='web')
        assert visit().returncode == 0
        assert (tmp_path / 'ran').read_text().splitlines()[1:] == ['--check', str(tmp_path / 'up.yml'), '-i', str(tmp_path / 'hosts.ini'), '--limit=web']
        assert [status for _, _, status in requests(site)] == ['done', 'done', 'done']

        # Two waiting: one start of the checker runs both, one after the other.
        both = [ask(site, 'patch-preview', limit='web').json['id'], ask(site, vmid='100').json['id']]
        assert [line.split(':')[0] for line in visit().stdout.splitlines() if line.startswith('Request ')] == [f'Request {i}' for i in both]
        assert [status for _, _, status in requests(site)] == ['done'] * 5

        # Homebase offers a job the file no longer has: the checker refuses it and says so.
        ask(site, 'patch-preview', limit='web')
        jobs['jobs'].pop()
        (tmp_path / '.config/homebase/jobs.json').write_text(json.dumps(jobs))
        (tmp_path / 'ran').unlink()
        visit()
        assert not (tmp_path / 'ran').exists() and site.system()['integration']['requests'][0]['exit_code'] == -1
    finally:
        web.shutdown()


def test_the_checker_never_runs_a_preview_only_job_for_real():
    from homebase.tools import ansible_jobs
    job = {'name': 'patch', 'playbook': 'up.yml', 'inventory': '', 'inputs': []}
    assert '--check' in ansible_jobs.command('/p', job, {})
    for given in ({}, {'run': True}, {'run': None}):   # "run" must say which variables, even if none
        with pytest.raises(ValueError):
            ansible_jobs.command('/p', {**job, **given}, {}, run=True)
    assert ansible_jobs.command('/p', {**job, 'run': {}}, {}, run=True) == ['ansible-playbook', '/p/up.yml']


def test_the_plugin_sends_messages_only_to_the_homebase_that_asked(monkeypatch):
    from types import SimpleNamespace
    from homebase.tools import ansible_callback

    posted = []
    monkeypatch.setattr(ansible_callback, 'homebases', lambda: [{'url': 'http://a'}, {'url': 'http://b'}])
    monkeypatch.setattr(ansible_callback, 'post', lambda settings, data, path='': posted.append((settings['url'], data)))
    monkeypatch.setattr(ansible_callback, 'context', SimpleNamespace(CLIARGS={'check': True}))

    def play(asked):
        if asked:
            monkeypatch.setenv('HOMEBASE_REQUEST', 'http://b 7')
        else:
            monkeypatch.delenv('HOMEBASE_REQUEST', raising=False)
        plugin = ansible_callback.CallbackModule()
        plugin.v2_playbook_on_start(SimpleNamespace(_file_name='/srv/lab/snap.yml'))
        named = SimpleNamespace(get_name=lambda: 'localhost')
        for result in ({'msg': {'action': 'PREVIEW ONLY'}}, {'censored': 'hidden by no_log'}):
            plugin.v2_runner_on_ok(SimpleNamespace(_host=named, _result=result,
                                                   _task=SimpleNamespace(args={}, action='ansible.builtin.debug', get_name=lambda: 'Show plan')))
        plugin.v2_playbook_on_stats(SimpleNamespace(processed={'localhost': 1}, summarize=lambda h: {'ok': 1, 'changed': 0, 'unreachable': 0, 'failures': 0}))

    play(False)
    assert [('request' in data, 'messages' in data) for _, data in posted] == [(False, False), (False, False)]
    posted.clear()
    play(True)
    by_url = dict(posted)
    assert 'request' not in by_url['http://a'] and by_url['http://b']['request'] == 7
    assert by_url['http://b']['messages'] == [{'task': 'Show plan', 'message': '{\n "action": "PREVIEW ONLY"\n}'}]


def test_the_checker_takes_no_more_jobs_when_it_ran_long(monkeypatch, tmp_path):
    from homebase.tools import ansible_jobs as checker
    clock, asked, broken = [0], [], []

    class Plugin:
        homebases = staticmethod(lambda: [{'url': 'a'}, {'url': 'b'}])

    def visit(_hb, settings, *_):
        asked.append(settings['url'])
        if settings['url'] in broken:
            raise OSError('down')
        clock[0] += 100   # each job takes this long, and there's always another
        return True
    monkeypatch.setattr(checker, 'LOCK', str(tmp_path / 'lock'))
    monkeypatch.setattr(checker, 'plugin', Plugin)
    monkeypatch.setattr(checker, 'allowed', lambda: ('/p', {}, {}))
    monkeypatch.setattr(checker, 'visit', visit)
    monkeypatch.setattr(checker.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(checker.sys, 'argv', ['homebase-jobs.py'])
    checker.main()
    assert asked == ['a', 'b', 'a']   # taking turns, and none after 4 minutes
    asked.clear()
    broken.append('a')
    with pytest.raises(SystemExit, match='a: down'):
        checker.main()
    assert asked == ['a', 'b', 'b', 'b']   # one that fails is asked once
