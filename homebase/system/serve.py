"""What the Docker image runs.

    python -m homebase.system.serve           start gunicorn, with HTTPS if HTTPS_PORT is set
    python -m homebase.system.serve --check   the container's health check
"""

import logging
import os
import ssl
import sys
import urllib.request
from pathlib import Path

from homebase import app, config
from homebase.system import certificates

GUNICORN_HTTPS = Path(__file__).with_name("gunicorn_https.py")


def port() -> int:
    """Inside the container; docker-compose.yml publishes the same one."""
    return config.HTTPS_PORT if config.HTTPS else 8080


def gunicorn_command() -> list[str]:
    command = ["gunicorn", "--workers", "2", "--bind", f"0.0.0.0:{port()}"]
    if config.HTTPS:
        cert, key = certificates.prepare(config.HTTPS_DIR, config.HTTPS_HOSTS)
        command += ["--config", str(GUNICORN_HTTPS), "--certfile", str(cert), "--keyfile", str(key)]
    else:
        # Threads, so a slow answer from the assistant's AI holds up nobody else (HTTPS has its own, above).
        command += ["--threads", "16"]
    # Called in each worker after the fork (no --preload), so the background
    # worker thread starts there (see scheduler.py).
    return command + ["app:create_app(scheduler=True)"]


def check() -> None:
    """Raises (so exits non-zero) unless the sign-in page answers."""
    scheme, context = "http", None
    if config.HTTPS:
        # Only to this container itself, so the certificate needn't be verified.
        scheme, context = "https", ssl._create_unverified_context()
    urllib.request.urlopen(f"{scheme}://127.0.0.1:{port()}/login", timeout=3, context=context)


def main() -> None:
    if sys.argv[1:] == ["--check"]:
        check()
        return
    app._configure_logging(config.DEBUG)
    if config.PORT not in (8080, config.HTTPS_PORT) and not config.HTTPS:
        logging.getLogger("homebase").warning(
            "PORT=%s does nothing in Docker. For HTTPS, set HTTPS_PORT instead.", config.PORT)
    try:
        command = gunicorn_command()
    except certificates.CertificateError as error:
        sys.exit(f"HTTPS can't start: {error}")
    # Replaces this process, so gunicorn is process 1 (restart.py relies on it).
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()
