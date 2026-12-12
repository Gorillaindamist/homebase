"""scanners/check_pihole.py: the DNS test against a tiny fake server, and judging the API's answers."""
import argparse
import socket
import sys
import threading
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scanners'))
import check_pihole as cp

NOW = 1_797_100_000
HEALTHY = {'blocking': {'blocking': 'enabled', 'timer': None},
           'summary': {'gravity': {'last_update': NOW - 86400, 'domains_being_blocked': 1234567},
                       'queries': {'total': 45210, 'percent_blocked': 18.24}, 'clients': {'active': 23}},
           'version': {'core': {'local': {'version': 'v6.6'}, 'remote': {'version': 'v6.6'}},
                       'docker': {'local': None, 'remote': None}},
           'messages': []}


@pytest.fixture
def dns(monkeypatch):
    """A DNS server on a free port; set `codes` to what it answers (None: says nothing)."""
    monkeypatch.setattr(cp, 'TIMEOUT', 0.1)
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(('127.0.0.1', 0))
    server.settimeout(5)
    codes = {'local': 0, 'internet': 3}

    def serve():
        while True:
            try:
                packet, sender = server.recvfrom(512)
            except OSError:
                return
            code = codes['local' if b'\x02pi\x04hole\x00' in packet else 'internet']
            if code is not None:
                server.sendto(packet[:2] + bytes([0x81, 0x80 | code]) + packet[4:], sender)
    threading.Thread(target=serve, daemon=True).start()
    yield server.getsockname()[1], codes
    server.close()


def args(port, **over):
    return argparse.Namespace(**{**dict(host='127.0.0.1', port=port, lookup='example.com', api='', owner='a',
                                        category='', expect_within=15, known='/nonexistent/known'), **over})


def checks(findings):
    return [f['fingerprint'] for f in findings]


@pytest.mark.parametrize('local, internet, expected', [
    (0, 3, []), (0, 0, []), (0, 2, ['upstream']), (0, None, ['upstream']), (None, None, ['dns'])])
def test_dns(dns, local, internet, expected):
    port, codes = dns
    codes.update(local=local, internet=internet)
    assert checks(cp.check_dns('127.0.0.1', port, 'example.com')) == expected


def test_a_dead_pihole_is_one_alert_and_not_a_complete_report(dns):
    port, codes = dns
    codes['local'] = None
    [only], _ = cp.build_reports(args(port), 'pw')
    assert checks(only['findings']) == ['dns'] and only['complete'] is False


def test_an_unreadable_api_never_hides_dns(dns, monkeypatch):
    def refuse(*_):
        raise urllib.error.HTTPError('u', 401, 'no', {}, None)
    monkeypatch.setattr(cp, 'read_api', refuse)
    (first, second), new = cp.build_reports(args(dns[0]), 'pw')
    assert new == {}
    assert first['findings'] == [] and first['complete'] is True and first['expect_within'] == 15
    assert checks(second['findings']) == ['api'] and second['complete'] is False
    assert 'password' in second['findings'][0]['description']
    assert len(cp.build_reports(args(dns[0]), '')[0]) == 1   # no password: DNS only


@pytest.mark.parametrize('change, expected', [
    ({}, []),
    ({'blocking': {'blocking': 'disabled', 'timer': None}}, ['blocking']),
    ({'blocking': {'blocking': 'disabled', 'timer': 60}}, []),      # paused, comes back by itself
    ({'blocking': {'blocking': 'unknown', 'timer': None}}, []),     # while lists load
    ({'summary': {'gravity': {'last_update': NOW - 15 * 86400}}}, ['blocklists']),
    ({'version': {'ftl': {'local': {'version': 'v6.8'}, 'remote': {'version': 'v6.9'}}}}, ['updates']),
    # In Docker the parts can't be updated one by one; only the image counts.
    ({'version': {'ftl': {'local': {'version': 'v6.8'}, 'remote': {'version': 'v6.9'}},
                  'docker': {'local': '2026.11.0', 'remote': '2026.11.0'}}}, []),
    ({'messages': [{'type': 'RATE_LIMIT'}, {'type': 'LOAD'}, {'type': 'LOAD'}]},
     ['message:LOAD', 'message:RATE_LIMIT']),
])
def test_judging_the_api(change, expected):
    assert checks(cp.judge('h', {**HEALTHY, **change}, NOW)) == expected


def test_facts_for_the_systems_page():
    assert cp.api_facts(HEALTHY, NOW) == [
        ['Blocking', 'On'], ['Blocklists updated', '1 day ago'], ['Version', 'v6.6'], ['Updates', 'Up to date'],
        ['Domains blocked', '1,234,567'], ['Queries, last 24 hours', '45,210'], ['Queries blocked', '18.2%'],
        ['Active devices', '23']]
    # Numbers a version doesn't give are left out, and never fail the check.
    bare = {**HEALTHY, 'version': {}, 'summary': {'gravity': {'last_update': 0}},
            'blocking': {'blocking': 'disabled', 'timer': 60}}
    assert cp.api_facts(bare, NOW) == [['Blocking', 'Paused, comes back by itself'], ['Blocklists updated', 'never'],
                                       ['Updates', 'Up to date']]


LEASE = {'hwaddr': 'B8:27:EB:11:22:33', 'ip': '10.0.0.5', 'name': 'kitchen-pi'}


def network(mac, ip='10.0.0.9', name=None, vendor=''):
    return {'hwaddr': mac, 'macVendor': vendor, 'ips': [{'ip': ip, 'name': name}]}


def test_devices_come_from_dhcp_and_the_network_table():
    found = cp.devices({'leases': [LEASE, {'hwaddr': 'aa:aa:aa:aa:aa:aa', 'ip': '10.0.0.6', 'name': '*'}],
                        'network': [network('b8:27:eb:11:22:33', vendor='Raspberry Pi'), network('cc:cc:cc:cc:cc:cc'),
                                    network('00:00:00:00:00:00'), network('ip-10.0.0.7')]})
    assert found == {
        'b8:27:eb:11:22:33': {'name': 'kitchen-pi', 'ip': '10.0.0.5', 'vendor': 'Raspberry Pi', 'dhcp': True},
        'cc:cc:cc:cc:cc:cc': {'name': '', 'ip': '10.0.0.9', 'vendor': '', 'dhcp': False},
        'aa:aa:aa:aa:aa:aa': {'name': '', 'ip': '10.0.0.6', 'vendor': '', 'dhcp': True}}


def test_each_new_device_is_reported_once_and_kept_until_it_is_sent(dns, monkeypatch, tmp_path, capsys):
    state = {**HEALTHY, 'summary': {'gravity': {'last_update': cp.time.time()}}, 'leases': [LEASE], 'network': []}
    sent = []
    monkeypatch.setattr(cp, 'read_api', lambda *_: state)
    monkeypatch.setattr(cp.report_findings, 'send', lambda report: sent.append(report) or {})
    monkeypatch.setenv('PIHOLE_PASSWORD', 'pw')
    monkeypatch.setattr(sys, 'argv', ['x', '127.0.0.1', '--port', str(dns[0]), '--known', str(tmp_path / 'known')])

    def run():
        sent.clear()
        cp.main()
        return [f for report in sent if report['source'].startswith('pihole-devices') for f in report['findings']]

    assert run() == []   # the first run only remembers
    assert 'Remembered 1 devices' in capsys.readouterr().out
    # A hostname is whatever the device says it is: a line break mustn't add a line to the file.
    state['leases'] = [LEASE, {'hwaddr': 'da:00:00:00:00:01', 'ip': '10.0.0.8', 'name': 'x\nee:ee:ee:ee:ee:ee'}]

    def down(report):
        raise SystemExit('Could not reach Homebase')
    with monkeypatch.context() as patch:
        patch.setattr(cp.report_findings, 'send', down)
        with pytest.raises(SystemExit):
            cp.main()
    [new] = run()        # not lost
    assert new['fingerprint'] == 'device:da:00:00:00:00:01' and 'private address' in new['description']
    assert run() == []
    assert cp.read_known(tmp_path / 'known') == {'b8:27:eb:11:22:33', 'da:00:00:00:00:01'}
