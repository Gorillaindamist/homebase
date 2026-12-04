"""Phone notifications: where the server will and won't send (SSRF), and how it connects."""

import socket
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone

import pytest

from homebase.common.errors import ValidationError
from homebase.features import push_endpoints as endpoints
from push_helpers import Phone, browser, people, push_on  # noqa: F401 (fixtures)

GOOD = 'https://web.push.apple.com/3/device/abc'


@pytest.mark.parametrize('url', [
    GOOD,
    'https://web.push.apple.com:443/3/device/abc',
    'https://api.push.apple.com/3/device/abc',
    'https://fcm.googleapis.com/fcm/send/abc:def',
    'https://updates.push.services.mozilla.com/wpush/v2/gAAA',
    'https://wns2-by3p.notify.windows.com/w/?token=abc',
])
def test_known_push_services_are_allowed(url):
    endpoints.validate(url)


@pytest.mark.parametrize('url', [
    'http://web.push.apple.com/3/device/abc',             # not https
    'https://web.push.apple.com:8443/x',                   # odd port
    'https://user:pass@web.push.apple.com/x',              # user info
    'https://web.push.apple.com@evil.example/x',           # user info hiding the real host
    'https://evil.example/x',                              # not a push service
    'https://push.apple.com.evil.example/x',               # suffix trick
    'https://evilpush.apple.com/x',                        # not a subdomain
    'https://.push.apple.com/x',
    'https://notify.windows.com/x',
    'https://127.0.0.1/x', 'https://[::1]/x', 'https://169.254.169.254/latest/meta-data/',
    'https://localhost/x', 'file:///etc/passwd', 'gopher://web.push.apple.com/x',
    'https://web.push.apple.com/x#frag',
    'https://web.push.apple.com/x y',
    'https://web.push.apple.com/' + 'a' * 3000,
    '', None, 42,
])
def test_everything_else_is_refused(url):
    with pytest.raises(ValidationError):
        endpoints.validate(url)


def test_subscribe_refuses_other_endpoints(app, people):
    body = Phone('x').subscription()
    body['endpoint'] = 'https://169.254.169.254/latest/meta-data/'
    response = people['alice'].post('/api/push/subscribe', json=body)
    assert response.status_code == 400
    assert people['alice'].get('/api/push/devices').json['devices'] == []


def fake_dns(monkeypatch, *addresses):
    calls = []

    def getaddrinfo(host, port, *args, **kwargs):
        calls.append(host)
        return [(socket.AF_INET6 if ':' in a else socket.AF_INET, socket.SOCK_STREAM, 6, '', (a, port))
                for a in addresses]
    monkeypatch.setattr(endpoints.socket, 'getaddrinfo', getaddrinfo)
    return calls


class FakePool:
    """Records how urllib3 was asked to connect; answers with `status`."""
    made = []

    def __init__(self, host, port, **kwargs):
        self.host, self.port, self.kwargs = host, port, kwargs
        FakePool.made.append(self)

    def urlopen(self, method, url, **kwargs):
        self.request = (method, url, kwargs)
        return FakeResponse(FakePool.status, FakePool.headers)

    def close(self):
        pass


class FakeResponse:
    def __init__(self, status, headers):
        self.status, self.headers, self.data = status, headers, b'{"reason":"x"}'


@pytest.fixture
def pool(monkeypatch):
    FakePool.made, FakePool.status, FakePool.headers = [], 201, {}
    monkeypatch.setattr(endpoints.urllib3, 'HTTPSConnectionPool', FakePool)
    return FakePool


@pytest.mark.parametrize('address', ['127.0.0.1', '10.0.0.5', '192.168.1.20', '172.16.0.1', '169.254.169.254',
                                     '100.64.0.1', '0.0.0.0', '224.0.0.1', '::1', 'fc00::1', 'fe80::1',
                                     '::ffff:127.0.0.1', '240.0.0.1'])
def test_names_that_resolve_to_private_addresses_are_refused(monkeypatch, pool, address):
    fake_dns(monkeypatch, '17.188.143.78', address)
    result = endpoints.post(GOOD, b'x', {})
    assert result.status is None and result.error.startswith('refused:')
    assert pool.made == []   # never connected


def test_it_connects_to_the_address_it_checked(monkeypatch, pool):
    calls = fake_dns(monkeypatch, '17.188.143.78')
    result = endpoints.post(GOOD + '?x=1', b'body', {'TTL': '60'})
    assert result.status == 201
    assert calls == ['web.push.apple.com']   # resolved once: DNS can't change between check and connect
    [made] = pool.made
    assert (made.host, made.port) == ('17.188.143.78', 443)
    assert made.kwargs['server_hostname'] == 'web.push.apple.com'      # TLS still checks the real name
    assert made.kwargs['assert_hostname'] == 'web.push.apple.com'
    assert made.kwargs['cert_reqs'] == 'CERT_REQUIRED'
    assert made.kwargs['timeout'].connect_timeout == endpoints.CONNECT_TIMEOUT
    assert made.kwargs['timeout'].read_timeout == endpoints.READ_TIMEOUT
    method, url, kwargs = made.request
    assert (method, url) == ('POST', '/3/device/abc?x=1')
    assert kwargs['redirect'] is False and kwargs['retries'] is False
    assert kwargs['headers']['Host'] == 'web.push.apple.com' and kwargs['body'] == b'body'


def test_a_redirect_is_not_followed(monkeypatch, pool):
    fake_dns(monkeypatch, '17.188.143.78')
    pool.status, pool.headers = 301, {'Location': 'http://169.254.169.254/'}
    result = endpoints.post(GOOD, b'x', {})
    assert result.status == 301 and len(pool.made) == 1


def test_unresolvable_names_are_temporary_failures(monkeypatch, pool):
    def fail(*_args, **_kwargs):
        raise socket.gaierror(-3, 'Temporary failure in name resolution')
    monkeypatch.setattr(endpoints.socket, 'getaddrinfo', fail)
    result = endpoints.post(GOOD, b'x', {})
    assert result.status is None and not result.error.startswith('refused:')


def test_a_refused_send_is_not_retried(app, people, push_on, monkeypatch):
    """Through the sender: an endpoint resolving to a private address fails at once."""
    from homebase import database
    from homebase.features import push
    phone = Phone('alice')
    people['alice'].post('/api/push/subscribe', json=phone.subscription())
    push_on.answers[phone.endpoint] = [endpoints.SendResult(None, error='refused: resolves to 10.0.0.1')]
    card = people['alice'].post('/api/cards', json={'title': 'Gate'}).json
    people['bob'].post(f"/api/cards/{card['id']}/comments", json={'body': 'hi'})
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        push.queue(conn)
        push.send_pending(conn, push_dir=app.config['PUSH_DIR'])
        assert conn.execute('SELECT status FROM push_deliveries').fetchone()[0] == 'failed'
    finally:
        conn.close()


@pytest.mark.parametrize('header, low, high', [
    ('120', 120, 120), ('0', 0, 0), (None, None, None), ('soon', None, None), ('99999999', 86400, 86400)])
def test_retry_after_in_seconds(header, low, high):
    value = endpoints.parse_retry_after(header)
    assert value == low == high if low is not None else value is None


def test_retry_after_as_an_http_date():
    when = datetime.now(timezone.utc) + timedelta(seconds=300)
    value = endpoints.parse_retry_after(format_datetime(when, usegmt=True))
    assert 290 <= value <= 301
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    assert endpoints.parse_retry_after(format_datetime(past, usegmt=True)) == 0
