"""gunicorn settings used only with HTTPS_PORT set (see serve.py)."""

import errno
import ssl

# Threads, because only those workers keep connections open between requests;
# otherwise every file would need its own TLS handshake.
worker_class = "gthread"
threads = 16
keepalive = 15
# Open browser connections would otherwise hold up a restart for 30 seconds.
graceful_timeout = 5

IDLE_SECONDS = 10


class TimeoutSSLSocket(ssl.SSLSocket):
    """A socket that never waits forever.

    gunicorn's threads read with no time limit. Browsers open spare connections
    and phones drop off the Wi-Fi without closing theirs, and each would occupy
    a thread for good.
    """

    def settimeout(self, value):
        super().settimeout(IDLE_SECONDS if value is None else value)

    def setblocking(self, flag):
        self.settimeout(None if flag else 0.0)

    def recv(self, *args, **kwargs):
        # Also covers the TLS handshake, which happens on the first read.
        try:
            return super().recv(*args, **kwargs)
        except TimeoutError:
            # gunicorn closes the connection quietly for this error.
            raise ConnectionResetError(errno.ECONNRESET, "idle connection") from None


def ssl_context(_config, default_ssl_context_factory):
    context = default_ssl_context_factory()
    context.sslsocket_class = TimeoutSSLSocket
    return context
