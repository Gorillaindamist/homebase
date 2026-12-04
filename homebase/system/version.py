"""Which version of Homebase this server runs, so open pages can tell when it changed.

A Home Screen app (and a tab left open) keeps running the code it loaded,
even after the server is updated. Every response carries this server's
version in X-Homebase-Version; the page compares it with the one it loaded
with and reloads (Homebase.version in static/js/core/api.js). As a backstop, a page that sends
an old version with a change gets 409 instead of saving it (app.py).

The version is the installed commit plus a hash of everything the browser
runs (templates and static files), so it changes with every update and with
edits that aren't committed yet. Every worker computes the same value.
"""

import hashlib
import re
from pathlib import Path

HEADER = "X-Homebase-Version"
_BROWSER_CODE = ("static", "templates")
_RELEASE_RE = re.compile(r"^## (\d+\.\d+\.\d+)\b", re.MULTILINE)


def build_id(package_dir: Path, commit: dict | None) -> str:
    digest = hashlib.sha256((commit or {}).get("sha", "").encode())
    for folder in _BROWSER_CODE:
        for path in sorted((package_dir / folder).rglob("*")):
            if path.is_file() and not path.name.endswith(":Zone.Identifier"):
                digest.update(str(path.relative_to(package_dir)).encode() + b"\0")
                digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def release_version(base: Path) -> str | None:
    """The newest release in CHANGELOG.md (e.g. "1.1.0"), for people to read; None if unknown."""
    try:
        match = _RELEASE_RE.search((base / "CHANGELOG.md").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None
    return match.group(1) if match else None
