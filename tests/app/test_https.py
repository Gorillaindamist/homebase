"""Optional HTTPS: the certificate, the cookie, and real connections."""
import os
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from helpers import admin_session
from homebase import config
from homebase.app import create_app
from homebase.system import certificates, serve

ROOT = Path(__file__).resolve().parents[2]


def text_of(cert):
    return subprocess.run(['openssl', 'x509', '-in', str(cert), '-noout', '-text'],
                          check=True, capture_output=True, text=True).stdout


def test_hosts_become_names():
    names = certificates.subject_alt_names(' 192.168.1.50, Homebase.local ,[fe80::1],localhost,')
    assert names == ['DNS:localhost', 'IP:127.0.0.1', 'IP:::1', 'IP:192.168.1.50',
                     'DNS:homebase.local', 'IP:fe80::1']


@pytest.mark.parametrize('bad', ['https://homebase', 'homebase:8080', '192.168.1.500',
                                 'a b', 'x\nsubjectAltName=DNS:evil', '-x', '192.168.1.0/24'])
def test_bad_hosts_are_refused(bad, tmp_path):
    with pytest.raises(certificates.CertificateError, match='HTTPS_HOSTS'):
        certificates.prepare(tmp_path / 'https', bad)
    assert list((tmp_path / 'https').iterdir()) == []


def test_makes_a_private_certificate_that_is_not_a_ca(tmp_path):
    certificates.prepare(tmp_path / 'https', '192.168.1.50')
    cert, key = tmp_path / 'https' / 'homebase.crt', tmp_path / 'https' / 'homebase.key'
    text = text_of(cert)
    assert 'IP Address:192.168.1.50' in text and 'DNS:localhost' in text
    assert 'CA:FALSE' in text and 'CA:TRUE' not in text
    assert key.stat().st_mode & 0o777 == 0o600
    assert cert.parent.stat().st_mode & 0o777 == 0o700
    assert sorted(p.name for p in cert.parent.iterdir()) == [
        'active-trust.crt', 'active.crt', 'active.key', 'homebase.crt', 'homebase.hosts', 'homebase.key']


def test_kept_until_the_hosts_change_or_it_nears_expiry(tmp_path, monkeypatch):
    cert, _ = certificates.prepare(tmp_path, 'one')
    first = cert.read_bytes()
    certificates.prepare(tmp_path, 'one')
    assert cert.read_bytes() == first
    certificates.prepare(tmp_path, 'one,two')
    second = cert.read_bytes()
    assert second != first and 'DNS:two' in text_of(cert)
    monkeypatch.setattr(certificates, 'RENEW_WITHIN_SECONDS', 900 * 24 * 3600)
    certificates.prepare(tmp_path, 'one,two')
    assert cert.read_bytes() != second


def test_own_certificate_wins_and_is_never_changed(tmp_path):
    made_cert, made_key = certificates.prepare(tmp_path / 'other', '')
    folder = tmp_path / 'https'
    folder.mkdir()
    (folder / 'own.crt').write_bytes(made_cert.read_bytes())
    with pytest.raises(certificates.CertificateError, match='own.key is missing'):
        certificates.prepare(folder, '')
    (folder / 'own.key').write_bytes(made_key.read_bytes())
    active, _ = certificates.prepare(folder, 'changed')
    assert active.read_bytes() == made_cert.read_bytes()
    assert (folder / 'own.crt').read_bytes() == made_cert.read_bytes()
    assert not (folder / 'homebase.crt').exists()


def test_own_key_must_match_and_have_no_password(tmp_path):
    cert, key = certificates.prepare(tmp_path / 'a', '')
    _, other_key = certificates.prepare(tmp_path / 'b', '')
    folder = tmp_path / 'https'
    folder.mkdir()
    (folder / 'own.crt').write_bytes(cert.read_bytes())
    (folder / 'own.key').write_bytes(other_key.read_bytes())
    with pytest.raises(certificates.CertificateError, match="can't be used together"):
        certificates.prepare(folder, '')
    subprocess.run(['openssl', 'ec', '-in', str(key), '-aes256', '-passout', 'pass:secret',
                    '-out', str(folder / 'own.key')], check=True, capture_output=True)
    with pytest.raises(certificates.CertificateError, match='has a password'):
        certificates.prepare(folder, '')


def test_off_by_default(monkeypatch):
    monkeypatch.setattr(config, 'HTTPS', False)
    monkeypatch.setattr(certificates, 'prepare', lambda *_: pytest.fail('made a certificate'))
    assert serve.gunicorn_command() == [
        'gunicorn', '--workers', '2', '--bind', '0.0.0.0:8080', 'app:create_app(scheduler=True)']


def test_one_setting_turns_it_on_and_picks_the_port():
    def ask(value):
        return subprocess.run(
            [sys.executable, '-c', 'from homebase import config; from homebase.system import serve; '
             'print(config.HTTPS, config.SESSION_COOKIE_SECURE, serve.port())'],
            cwd=ROOT, check=True, capture_output=True, text=True,
            env={**os.environ, 'HTTPS_PORT': value, 'SESSION_COOKIE_SECURE': 'false'}).stdout.split()
    assert ask('') == ['False', 'False', '8080']
    assert ask('9443') == ['True', 'True', '9443']


@pytest.mark.parametrize('https, name', [(False, 'session'), (True, 'session_https')])
def test_cookie_name_differs_so_https_can_be_turned_off(tmp_path, monkeypatch, https, name):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    monkeypatch.setattr(config, 'HTTPS', https)
    assert create_app(tmp_path / 'test.db').config['SESSION_COOKIE_NAME'] == name


# --- Server Status: the download, and the owner's own certificate -------------

class Authority:
    """A throwaway CA, as a homelab owner would have."""

    def __init__(self, folder):
        self.folder = folder
        folder.mkdir()
        self.openssl('req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-noenc',
                     '-subj', '/CN=Test CA', '-days', '30', '-keyout', 'ca.key', '-out', 'ca.crt')
        self.certificate = (folder / 'ca.crt').read_text()

    def openssl(self, *args):
        subprocess.run(['openssl', *args], cwd=self.folder, check=True, capture_output=True)

    def sign(self, csr, names='DNS:localhost', days='30'):
        (self.folder / 'in.csr').write_text(csr)
        (self.folder / 'ext').write_text(f'subjectAltName={names}\n' if names else 'keyUsage=digitalSignature\n')
        self.openssl('x509', '-req', '-in', 'in.csr', '-CA', 'ca.crt', '-CAkey', 'ca.key', '-days', days,
                     '-extfile', 'ext', '-out', 'out.crt')
        return (self.folder / 'out.crt').read_text()

    def pair(self, **options):
        """(certificate, key) for a key made outside Homebase."""
        self.openssl('req', '-new', '-newkey', 'rsa:2048', '-noenc', '-subj', '/CN=localhost',
                     '-keyout', 'pair.key', '-out', 'pair.csr')
        return self.sign((self.folder / 'pair.csr').read_text(), **options), (self.folder / 'pair.key').read_text()


class Board:
    """The app as an administrator sees it; start() is a (re)start."""

    def __init__(self, tmp_path):
        self.path, self.folder = tmp_path, tmp_path / 'https'
        self.start()

    def start(self):
        if config.HTTPS:
            certificates.prepare(config.HTTPS_DIR, config.HTTPS_HOSTS)
        self.app = create_app(self.path / 'test.db')
        # The shared sign-in helper reads the cookie by its usual name.
        self.app.config['SESSION_COOKIE_NAME'] = 'session'
        self.app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
        self.client = self.app.test_client(use_cookies=False)
        self.headers = admin_session(self.app)

    def call(self, method, path='/api/status/certificate', **body):
        return self.client.open(path, method=method, headers=self.headers, json=body or None)

    def https(self):
        return self.call('GET', '/api/status').json['https']

    def csr(self):
        return self.call('POST', '/api/status/certificate/request').json['csr']

    def files(self):
        return {p.name: p.read_bytes() for p in self.folder.iterdir() if p.name.startswith(('own', 'request'))}


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    monkeypatch.setattr(config, 'HTTPS', True)
    monkeypatch.setattr(config, 'HTTPS_HOSTS', 'localhost,192.168.1.50')
    monkeypatch.setattr(config, 'HTTPS_DIR', tmp_path / 'https')
    return Board(tmp_path)


@pytest.fixture
def authority(tmp_path):
    return Authority(tmp_path / 'ca')


def test_admins_download_the_certificate_but_never_the_key(board):
    download = board.call('GET')
    assert download.data == (board.folder / 'homebase.crt').read_bytes()
    assert b'PRIVATE KEY' not in download.data
    assert 'filename=homebase.crt' in download.headers['Content-Disposition']
    openssl = subprocess.run(['openssl', 'x509', '-in', str(board.folder / 'homebase.crt'), '-noout',
                              '-fingerprint', '-sha256'], check=True, capture_output=True, text=True).stdout
    status = board.https()
    assert openssl.strip().endswith('=' + status['fingerprint'])
    assert not status['own'] and not status['restart_needed']


def test_needs_a_signed_in_admin_and_csrf(board):
    for method, path in [('GET', ''), ('PUT', ''), ('DELETE', ''), ('POST', '/request')]:
        url = '/api/status/certificate' + path
        assert board.client.open(url, method=method).status_code == (401 if method == 'GET' else 403)
        if method != 'GET':
            cookie_only = {'Cookie': board.headers['Cookie']}
            assert board.client.open(url, method=method, headers=cookie_only).status_code == 403
    assert board.files() == {}


def test_nothing_is_accepted_over_plain_http(board, authority, monkeypatch):
    monkeypatch.setattr(config, 'HTTPS', False)
    board.start()
    certificate, key = authority.pair()
    assert board.https() is None
    assert [board.call('GET').status_code, board.call('PUT', certificate=certificate, key=key).status_code,
            board.call('DELETE').status_code,
            board.call('POST', '/api/status/certificate/request').status_code] == [404] * 4
    assert board.files() == {}


def test_a_signed_request_is_used_after_a_restart(board, authority):
    csr = board.csr()
    assert board.csr() == csr   # downloading it again doesn't invalidate the first
    assert 'PRIVATE' not in csr
    served = (board.folder / 'active.crt').read_bytes()
    answer = board.call('PUT', certificate=authority.sign(csr), ca=authority.certificate)
    assert answer.status_code == 200, answer.json
    assert answer.json['restart_needed'] and not answer.json['own']
    assert (board.folder / 'active.crt').read_bytes() == served   # nothing changes under a running server
    assert sorted(board.files()) == ['own-ca.crt', 'own.crt', 'own.key']
    assert (board.folder / 'own.key').stat().st_mode & 0o777 == 0o600

    board.start()
    status = board.https()
    assert status['own'] and not status['restart_needed']
    download = board.call('GET')
    assert download.text == authority.certificate
    assert 'homebase-ca.crt' in download.headers['Content-Disposition']

    # A renewal of the same key needs neither the key nor the CA again.
    answer = board.call('PUT', certificate=authority.sign(csr))
    assert answer.status_code == 200, answer.json
    board.start()
    assert board.call('GET').text == authority.certificate

    assert board.call('DELETE').json['restart_needed']
    assert board.files() == {}
    board.start()
    assert not board.https()['own']
    log = (board.path / 'activity.log').read_text()
    assert all(f'"https.{action}"' in log for action in ('request', 'install', 'remove'))


def test_a_certificate_with_its_key(board, authority):
    certificate, key = authority.pair()
    # A key pasted into the certificate or CA file must not become downloadable.
    answer = board.call('PUT', certificate=certificate + key, key=key, ca=authority.certificate + key)
    assert answer.status_code == 200, answer.json
    board.start()
    assert b'PRIVATE' not in board.call('GET').data
    assert 'PRIVATE' not in (board.path / 'activity.log').read_text()
    # Without a CA there is nothing to hand to AIs.
    other = Authority(board.path / 'other')
    certificate, key = other.pair()
    assert board.call('PUT', certificate=certificate, key=key).status_code == 200
    board.start()
    assert not board.https()['can_download'] and board.call('GET').status_code == 404


def test_a_bad_upload_changes_nothing(board, authority):
    certificate, key = authority.pair()
    assert board.call('PUT', certificate=certificate, key=key).status_code == 200
    board.csr()
    before = board.files()
    other = Authority(board.path / 'other')
    _, other_key = other.pair()
    wrong_name, wrong_name_key = authority.pair(names='DNS:elsewhere')
    no_names, no_names_key = authority.pair(names='')
    expired, expired_key = authority.pair(days='0')
    time.sleep(1.1)
    for body, message in [
        ({'certificate': 'hello'}, 'PEM'),
        ({'certificate': certificate, 'key': 'hello'}, 'private key'),
        ({'certificate': certificate, 'key': other_key}, "can't be used together"),
        ({'certificate': wrong_name}, "doesn't belong"),
        ({'certificate': wrong_name, 'key': wrong_name_key}, "isn't valid for localhost"),
        ({'certificate': no_names, 'key': no_names_key}, "isn't valid for localhost"),
        ({'certificate': expired, 'key': expired_key}, 'expired'),
        ({'certificate': certificate, 'key': key, 'ca': other.certificate}, "can't be verified"),
        ({'certificate': 5}, 'must be text'),
    ]:
        answer = board.call('PUT', **body)
        assert answer.status_code == 400 and message in answer.json['error'], (message, answer.json)
        assert str(board.folder) not in answer.json['error']
    assert board.files() == before


def test_notice_never_comes_before_a_restart_would_renew():
    running = {'expires': '2029-03-06'}
    due = {day: certificates.expiry_notice(running, date.fromisoformat(day)) for day in (
        '2029-02-04', '2029-02-05', '2029-02-27', '2029-02-28', '2029-03-06', '2029-03-07')}
    assert list(due.values()) == [None, '30', '30', '7', '7', '0']
    # Midnight on the first day of the notice, for a certificate ending at 23:59:59.
    left = datetime(2029, 3, 6, 23, 59, 59) - datetime(2029, 2, 5)
    assert left.total_seconds() < certificates.RENEW_WITHIN_SECONDS


def test_admins_are_reminded_once_per_stage(board):
    def bell(headers):
        items = board.client.get('/api/notifications', headers=headers).json['items']
        return [item['detail'].split()[:3] for item in items if item['kind'] == 'certificate']

    def expires_in(days):
        day = (datetime.now(timezone.utc) + timedelta(days=days)).date().isoformat()
        board.app.config['HTTPS_CERTIFICATE']['expires'] = day
        return day

    assert bell(board.headers) == [] and not board.https()['expires_soon']
    month = expires_in(20)
    assert board.https()['expires_soon']
    assert bell(board.headers) == bell(board.headers) == [['30', month, 'self-signed']]
    board.call('POST', '/api/notifications/read')
    assert len(bell(board.headers)) == 1   # reading it doesn't bring it back
    week = expires_in(3)
    assert bell(board.headers) == [['7', week, 'self-signed'], ['30', month, 'self-signed']]

    # Not for regular users, nor for an API key on an administrator's account.
    for username, role in [('alice', 'user'), ('second', 'admin')]:
        assert board.call('POST', '/api/users', username=username, password='password-12345',
                          role=role).status_code == 201
    users = {user['username']: user['id'] for user in board.call('GET', '/api/users').json}
    key = board.call('POST', f'/api/users/{users["second"]}/api-key').json['token']
    assert bell(admin_session(board.app, 'alice')) == []
    assert bell({'Authorization': 'Bearer ' + key}) == []
    assert bell(admin_session(board.app, 'second')) == [['7', week, 'self-signed']]


def test_a_request_needs_the_addresses(board, monkeypatch):
    monkeypatch.setattr(config, 'HTTPS_HOSTS', '')
    answer = board.call('POST', '/api/status/certificate/request')
    assert answer.status_code == 400 and 'HTTPS_HOSTS' in answer.json['error']


@pytest.fixture
def server(tmp_path, monkeypatch):
    """The real gunicorn command on a free port, with HTTPS."""
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(config, 'HTTPS', True)
    monkeypatch.setattr(config, 'HTTPS_PORT', port)
    monkeypatch.setattr(config, 'HTTPS_HOSTS', '')
    monkeypatch.setattr(config, 'HTTPS_DIR', tmp_path / 'https')
    # The real settings, with a shorter wait so the tests are quick.
    settings = serve.GUNICORN_HTTPS.read_text()
    assert 'IDLE_SECONDS = 10\n' in settings
    (tmp_path / 'settings.py').write_text(settings.replace('IDLE_SECONDS = 10\n', 'IDLE_SECONDS = 1\n'))
    replace = {f'0.0.0.0:{port}': f'127.0.0.1:{port}', str(serve.GUNICORN_HTTPS): str(tmp_path / 'settings.py')}
    command = [replace.get(part, part) for part in serve.gunicorn_command()]
    process = subprocess.Popen(
        [sys.executable, '-m', *command], cwd=ROOT, stderr=subprocess.DEVNULL,
        env={**os.environ, 'HTTPS_PORT': str(port), 'SECRET_KEY': 'test-secret-' * 5,
             'DATABASE_PATH': str(tmp_path / 'test.db')})
    try:
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        yield port, tmp_path / 'https' / 'homebase.crt'
    finally:
        process.terminate()
        process.wait(20)


def test_serves_https_to_clients_that_trust_the_certificate(server):
    port, cert = server
    # The default context is what Python clients use: full verification.
    trusting = ssl.create_default_context(cafile=str(cert))
    # More idle connections than there are threads (2 x 16), as left behind by
    # browsers and phones: they must be dropped, not
    # block everyone else for good.
    idle = [socket.create_connection(('127.0.0.1', port)) for _ in range(40)]
    try:
        for host in ('localhost', '127.0.0.1'):
            with urllib.request.urlopen(f'https://{host}:{port}/api/auth/csrf',
                                        timeout=40, context=trusting) as answer:
                cookie = answer.headers['Set-Cookie']
                assert cookie.startswith('session_https=') and 'Secure' in cookie
        with pytest.raises(urllib.error.URLError, match='CERTIFICATE_VERIFY_FAILED'):
            urllib.request.urlopen(f'https://localhost:{port}/login', timeout=40)
    finally:
        for connection in idle:
            connection.close()


def test_a_connection_idle_after_the_handshake_is_closed(server):
    port, cert = server
    trusting = ssl.create_default_context(cafile=str(cert))
    with socket.create_connection(('127.0.0.1', port), timeout=25) as raw:
        with trusting.wrap_socket(raw, server_hostname='localhost') as connection:
            assert connection.recv(1) == b''   # what a browser's spare connection sees
