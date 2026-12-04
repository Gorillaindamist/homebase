"""Where pushes may go, and the one HTTP request that sends each.

A browser hands us its subscription's endpoint: a URL at its vendor's push
service. That URL comes from the client, so the server must never be talked
into posting somewhere else (SSRF). Three layers:

1. The URL must be https on port 443 at a known push service (ALLOWED_*).
2. Right before sending, the name is resolved and every address must be public:
   no private, loopback, link-local, multicast, reserved or unspecified ones.
3. The connection goes to the address that was checked (TLS still verifies the
   push service's name), so DNS can't change in between. Redirects are never
   followed and every request has a time limit.
"""

import email.utils
import ipaddress
import socket
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import certifi
import urllib3

from homebase.common.errors import ValidationError

# Apple (Safari and Home Screen apps), Google (Chrome), Mozilla (Firefox), Microsoft (Edge).
ALLOWED_HOSTS = frozenset({
    "web.push.apple.com",
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
})
ALLOWED_SUFFIXES = (".push.apple.com", ".notify.windows.com")
ENDPOINT_MAX_LENGTH = 2048
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 10
RETRY_AFTER_MAX = 24 * 3600


class UnsafeEndpoint(Exception):
    """The endpoint resolves somewhere we must not send to."""


@dataclass
class SendResult:
    status: int | None            # HTTP status, None when no answer came back
    retry_after: float | None = None
    error: str | None = None


def allowed_host(host: str) -> bool:
    host = host.lower().rstrip(".")
    return host in ALLOWED_HOSTS or any(host.endswith(suffix) and len(host) > len(suffix)
                                        for suffix in ALLOWED_SUFFIXES)


def validate(endpoint) -> tuple[str, str]:
    """(host, path?query) of a push endpoint we may send to, or ValidationError."""
    if not isinstance(endpoint, str) or not endpoint or len(endpoint) > ENDPOINT_MAX_LENGTH:
        raise ValidationError("endpoint must be a push service URL.")
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        raise ValidationError("endpoint must be a push service URL.") from None
    if parts.scheme != "https":
        raise ValidationError("endpoint must use https.")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValidationError("endpoint must not contain a user name or password.")
    if port not in (None, 443):
        raise ValidationError("endpoint must use the standard https port.")
    if parts.fragment:
        raise ValidationError("endpoint must not contain a fragment.")
    host = (parts.hostname or "").lower()
    if not host or not allowed_host(host):
        raise ValidationError("That browser's push service isn't supported.")
    if any(ch.isspace() for ch in endpoint):
        raise ValidationError("endpoint must be a push service URL.")
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    return host, path


def unsafe_address(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified or not ip.is_global)


def resolve(host: str) -> list[str]:
    """The host's addresses, all public, or UnsafeEndpoint."""
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise ConnectionError(f"could not resolve {host}: {error}") from None
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses:
        raise ConnectionError(f"could not resolve {host}")
    bad = [a for a in addresses if unsafe_address(a)]
    if bad:
        raise UnsafeEndpoint(f"{host} resolves to a non-public address ({bad[0]})")
    return addresses


def parse_retry_after(value) -> float | None:
    """Seconds to wait from a Retry-After header (seconds or an HTTP date)."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return min(float(value), RETRY_AFTER_MAX)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    return max(0.0, min(when.timestamp() - time.time(), RETRY_AFTER_MAX))


def _post(address: str, host: str, path: str, body: bytes, headers: dict) -> urllib3.BaseHTTPResponse:
    pool = urllib3.HTTPSConnectionPool(
        address, 443, server_hostname=host, assert_hostname=host,
        cert_reqs="CERT_REQUIRED", ca_certs=certifi.where(),
        timeout=urllib3.Timeout(connect=CONNECT_TIMEOUT, read=READ_TIMEOUT),
        retries=False, maxsize=1)
    try:
        return pool.urlopen("POST", path, body=body, headers={**headers, "Host": host},
                            redirect=False, retries=False, assert_same_host=False, preload_content=True)
    finally:
        pool.close()


def post(endpoint: str, body: bytes, headers: dict) -> SendResult:
    """Send one push. Never raises for network trouble: the result says what happened."""
    try:
        host, path = validate(endpoint)
        addresses = resolve(host)
    except ValidationError as error:
        return SendResult(None, error=f"refused: {error}")
    except UnsafeEndpoint as error:
        return SendResult(None, error=f"refused: {error}")
    except ConnectionError as error:
        return SendResult(None, error=str(error))
    last_error = "no address answered"
    for address in addresses:
        try:
            response = _post(address, host, path, body, headers)
        except (urllib3.exceptions.NewConnectionError, urllib3.exceptions.ConnectTimeoutError) as error:
            last_error = f"connect: {type(error).__name__}"
            continue   # try the next address
        except urllib3.exceptions.HTTPError as error:
            return SendResult(None, error=f"{type(error).__name__}: {error}"[:300])
        except OSError as error:
            return SendResult(None, error=f"{type(error).__name__}: {error}"[:300])
        return SendResult(response.status, parse_retry_after(response.headers.get("Retry-After")),
                          None if response.status < 300 else response.data[:300].decode("utf-8", "replace"))
    return SendResult(None, error=last_error)
