"""The folder the web app and the checks container share (CHECKS_DIR).

    public.pem          the container's public key, to seal tools' keys with
    alive               touched by the container on every round
    jobs.json           web app -> container: {id: {"sealed", "every", "paused"}}
    tests/<token>.json  web app -> container: try these settings once
    results/<token>.json   the answer to that
    reports/<id>.json   container -> web app: one round of checks
    weather-place.json  web app -> container: where the house is (features/weather.py)
    weather.json        container -> web app: the forecast for it

Neither side trusts what it reads here: sizes are capped and links not followed.
"""

import json
import os
from pathlib import Path

MAX_BYTES = 1_200_000


def read_json(path: Path):
    """The JSON object in a file, or None if it's missing, too big or not one."""
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as file:
            raw = file.read(MAX_BYTES + 1)
        data = json.loads(raw) if len(raw) <= MAX_BYTES else None
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def write(path: Path, data) -> None:
    """Replace a file in one step, so the other side never sees half of it."""
    path.parent.mkdir(mode=0o700, exist_ok=True)
    temporary = path.with_name("." + path.name + ".tmp")
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
        file.write(data if isinstance(data, bytes) else json.dumps(data).encode())
    os.replace(temporary, path)
