"""Restarting the app from Settings → Updates.

In the Docker image, gunicorn is the container's first process. Asking it to
stop ends the container, and the compose file's `restart: unless-stopped`
starts it again. No Docker access is needed, and the machine isn't rebooted.
"""

import os
import signal
from pathlib import Path

from homebase.features import activity
from homebase.system import updates


class RestartRefused(Exception):
    """The app can't be restarted right now; the text says why."""


def supported() -> bool:
    """Only as a gunicorn worker under process 1: elsewhere nothing would start
    the app again, and the parent process could be someone's shell."""
    try:
        command = Path("/proc/1/cmdline").read_bytes()
    except OSError:
        return False
    return os.getppid() == 1 and b"gunicorn" in command


def restart() -> None:
    if not supported():
        raise RestartRefused("Restarting from here only works in the Docker setup.")
    if updates.current()["state"] in ("requested", "running"):
        raise RestartRefused("An update is running. It restarts Homebase itself.")
    activity.record("app.restart")
    # Graceful: gunicorn lets the workers finish the requests they have,
    # including this one.
    os.kill(1, signal.SIGTERM)
