"""Servers an Ansible server knows about: watched with one click, and followed when they get another address."""
import json

import pytest

from helpers import activity_log, bearer
from homebase import config, database
from test_playbooks import host, run, site  # noqa: F401  (the fixture)


def tell(site, **hosts):
    """The checker's visit, with its inventory."""
    response = site.app.test_client().post('/api/integrations/requests/take', json={'jobs': [], 'hosts': hosts, 'version': 3}, headers=bearer(site.key))
    assert response.status_code == 200, response.json


def watch(site, *names):
    return site.browser.post(f'/api/integrations/{site.id}/watch', json={'hosts': list(names)})


def watched(site):
    return {s['system']: s['address'] for s in site.browser.get('/api/systems').json if s['integration']['tool'] == 'server'}


def test_watching_servers_of_the_inventory(site):
    tell(site, web='10.0.0.7', db='10.0.0.8', alias='10.0.0.7', bad='not an address')
    assert site.system()['integration']['hosts'] == {'web': '10.0.0.7', 'db': '10.0.0.8', 'alias': '10.0.0.7'}
    assert watch(site, 'web', 'db', 'alias').status_code == 201   # alias is web's machine
    assert watched(site) == {'web': '10.0.0.7', 'db': '10.0.0.8'}
    assert [e['action'] for e in activity_log(site.app, 'integration.create')][-2:] == ['integration.create'] * 2


@pytest.mark.parametrize('names', [None, [], ['other'], 'web', [['web']], ['web', 'bad']])
def test_only_servers_it_knows(site, names):
    tell(site, web='10.0.0.7', bad='not an address')
    assert site.browser.post(f'/api/integrations/{site.id}/watch', json={'hosts': names}).status_code == 400
    assert watched(site) == {}


def test_a_server_that_moves_is_followed_and_its_alert_goes(site):
    tell(site, web='10.0.0.7')
    [new] = watch(site, 'web').json['ids']
    from homebase.features import integrations
    conn = database.connect(site.app.config['DATABASE_PATH'])
    down = {'reports': {'server': {'complete': True, 'facts': [['Server', 'Down']],
                                   'findings': [{'fingerprint': 'up', 'severity': 'critical', 'title': '[10.0.0.7] is down', 'description': ''}]}}}
    with site.app.app_context():
        assert integrations._apply(conn, integrations.get(conn, new), down) == ''
    assert [c[0] for c in site.cards().values()] == ['todo']
    tell(site, web='10.0.0.20')
    assert watched(site) == {'web': '10.0.0.20'}
    assert [c[0] for c in site.cards().values()] == ['done']
    assert conn.execute("SELECT COUNT(*) FROM automation_systems WHERE address = '10.0.0.7'").fetchone()[0] == 0
    row = integrations.get(conn, new)
    conn.close()
    assert json.loads((config.CHECKS_DIR / 'jobs.json').read_text())[str(new)]['sealed'] == row['sealed']
    tell(site)   # switched off, so not in the inventory: still watched, where it was
    assert watched(site) == {'web': '10.0.0.20'}


def test_a_new_server_may_get_an_old_ones_address(site):
    tell(site, old='10.0.0.7', new='10.0.0.8')
    watch(site, 'old', 'new')
    tell(site, new='10.0.0.7')   # old was deleted
    assert watched(site) == {'new': '10.0.0.7'}


def test_two_servers_may_swap_addresses(site):
    tell(site, a='10.0.0.7', b='10.0.0.8')
    watch(site, 'a', 'b')
    tell(site, a='10.0.0.8', b='10.0.0.7')
    assert watched(site) == {'a': '10.0.0.8', 'b': '10.0.0.7'}


def test_a_move_never_takes_an_address_that_is_in_use(site):
    site.browser.post('/api/integrations', json={'tool': 'server', 'address': '10.0.0.9', 'name': 'mine', 'owner': 1})
    tell(site, a='10.0.0.7', b='10.0.0.8')
    watch(site, 'a', 'b')
    tell(site, a='10.0.0.9', b='10.0.0.8')   # your own connection
    tell(site, a='10.0.0.8', b='10.0.0.8')   # b really is there
    assert watched(site) == {'mine': '10.0.0.9', 'a': '10.0.0.7', 'b': '10.0.0.8'}


def test_scripts_from_before_send_addresses_with_playbooks(site):
    site.send(run({'web': {**host(), 'address': '10.0.0.7'}}))
    assert watch(site, 'web').status_code == 201
    site.send(run({'web': {**host(), 'address': '10.0.0.20'}}, playbook='playbooks/other.yml'))
    assert watched(site) == {'web': '10.0.0.20'}


def test_a_problem_while_following_costs_no_job(site, monkeypatch):
    from homebase.common.errors import ConflictError
    from homebase.features import integrations

    def broken(*args):
        raise ConflictError('no checks container')
    monkeypatch.setattr(integrations, 'follow', broken)
    tell(site, web='10.0.0.7')   # answers 200


def test_a_bad_inventory_is_refused(site):
    for hosts in ([], {'web': 7}, {str(n): 'x' for n in range(501)}):
        response = site.app.test_client().post('/api/integrations/requests/take', json={'jobs': [], 'hosts': hosts}, headers=bearer(site.key))
        assert response.status_code == 400
