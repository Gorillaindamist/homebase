"""Optional HTTPS: the certificate, the cookie, and real connections."""
import os
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import certificates
import config
import serve
from app import create_app
from helpers import admin_session

ROOT = Path(__file__).resolve().parent.parent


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
    cert, key = certificates.prepare(tmp_path / 'https', '192.168.1.50')
    text = text_of(cert)
    assert 'IP Address:192.168.1.50' in text and 'DNS:localhost' in text
    assert 'CA:FALSE' in text and 'CA:TRUE' not in text
    assert key.stat().st_mode & 0o777 == 0o600
    assert cert.parent.stat().st_mode & 0o777 == 0o700
    assert sorted(p.name for p in cert.parent.iterdir()) == [
        'homebase.crt', 'homebase.hosts', 'homebase.key']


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
    assert certificates.prepare(folder, 'changed') == (folder / 'own.crt', folder / 'own.key')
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
        'gunicorn', '--workers', '2', '--bind', '0.0.0.0:8080', 'app:create_app()']


def test_one_setting_turns_it_on_and_picks_the_port():
    def ask(value):
        return subprocess.run(
            [sys.executable, '-c', 'import config, serve; print(config.HTTPS, config.SESSION_COOKIE_SECURE, serve.port())'],
            cwd=ROOT, check=True, capture_output=True, text=True,
            env={**os.environ, 'HTTPS_PORT': value, 'SESSION_COOKIE_SECURE': 'false'}).stdout.split()
    assert ask('') == ['False', 'False', '8080']
    assert ask('9443') == ['True', 'True', '9443']


@pytest.mark.parametrize('https, name', [(False, 'session'), (True, 'session_https')])
def test_cookie_name_differs_so_https_can_be_turned_off(tmp_path, monkeypatch, https, name):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    monkeypatch.setattr(config, 'HTTPS', https)
    assert create_app(tmp_path / 'test.db').config['SESSION_COOKIE_NAME'] == name


def test_admins_download_the_certificate_but_never_the_key(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    monkeypatch.setattr(config, 'HTTPS_DIR', tmp_path / 'https')
    cert, key = certificates.prepare(tmp_path / 'https', '')

    def answer(https):
        monkeypatch.setattr(config, 'HTTPS', https)
        app = create_app(tmp_path / 'test.db')
        # The shared sign-in helper reads the cookie by its usual name.
        app.config['SESSION_COOKIE_NAME'] = 'session'
        app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
        client = app.test_client(use_cookies=False)
        assert client.get('/api/status/certificate').status_code == 401
        headers = admin_session(app)
        return (client.get('/api/status/certificate', headers=headers),
                client.get('/api/status', headers=headers).json['certificate_fingerprint'])

    download, fingerprint = answer(https=True)
    assert download.data == cert.read_bytes() and b'PRIVATE KEY' not in download.data
    assert 'filename=homebase.crt' in download.headers['Content-Disposition']
    openssl = subprocess.run(['openssl', 'x509', '-in', str(cert), '-noout', '-fingerprint', '-sha256'],
                             check=True, capture_output=True, text=True).stdout
    assert openssl.strip().endswith('=' + fingerprint)

    download, fingerprint = answer(https=False)
    assert download.status_code == 404 and fingerprint is None

    # With the owner's own certificate there is nothing of ours to trust.
    (tmp_path / 'https' / 'own.crt').write_bytes(cert.read_bytes() + key.read_bytes())
    download, fingerprint = answer(https=True)
    assert download.status_code == 404 and fingerprint is None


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
    settings = (ROOT / 'gunicorn_https.py').read_text()
    assert 'IDLE_SECONDS = 10\n' in settings
    (tmp_path / 'settings.py').write_text(settings.replace('IDLE_SECONDS = 10\n', 'IDLE_SECONDS = 1\n'))
    replace = {f'0.0.0.0:{port}': f'127.0.0.1:{port}', 'gunicorn_https.py': str(tmp_path / 'settings.py')}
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
