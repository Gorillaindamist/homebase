"""The server's VAPID key: how push services know alerts come from this Homebase.

One P-256 key per install, made on first use and kept in data/push/vapid_private.pem
(PUSH_DIR). Browsers bind each subscription to its public half, so losing the
file means every phone has to turn notifications on again: backup.sh copies it.

Every gunicorn worker may make one at the same moment. Each writes its own to a
private temporary file and hard-links it into place; os.link fails if the name
exists, so exactly one wins and the others read the winner's.
"""

import base64
import logging
import os
import stat
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid02, _check_sub

from homebase import config

KEY_NAME = "vapid_private.pem"
logger = logging.getLogger("homebase")

# Contacts Apple's push service turns away (BadJwtToken): it wants a real address.
_REFUSED_CONTACT_HOSTS = ("localhost", "localdomain", "local", "example", "invalid", "test", "lan", "home")


def key_path(push_dir: Path | None = None) -> Path:
    return Path(push_dir or config.PUSH_DIR) / KEY_NAME


def contact_problem(contact: str) -> str | None:
    """Why PUSH_CONTACT can't be used, or None if it can."""
    if not contact:
        return "PUSH_CONTACT is not set."
    parts = urlsplit(contact)
    if parts.scheme == "mailto":
        address = parts.path
        if "@" not in address:
            return "PUSH_CONTACT must be mailto:you@your-domain or an https:// address."
        host = address.rsplit("@", 1)[1].lower()
    elif parts.scheme == "https":
        host = (parts.hostname or "").lower()
    else:
        return "PUSH_CONTACT must start with mailto: or https://."
    labels = host.split(".")
    if len(labels) < 2 or not all(labels) or labels[-1] in _REFUSED_CONTACT_HOSTS \
            or labels[-2] == "example" or labels[0] == "localhost":
        return "PUSH_CONTACT needs a real domain; push services refuse localhost and example addresses."
    if not _check_sub(contact):
        # The same rule the signing library applies to every alert, so the two can't disagree.
        return "PUSH_CONTACT must be mailto:you@your-domain or just https://your-domain (no path after it)."
    return None


def disabled_reason() -> str | None:
    """Why phone notifications are off on this server, or None when they're on."""
    if not config.PUSH_ENABLED:
        return "Phone notifications are turned off on this server (PUSH_ENABLED)."
    return contact_problem(config.PUSH_CONTACT)


def _secure_dir(folder: Path) -> None:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    mode = stat.S_IMODE(folder.stat().st_mode)
    if mode & 0o077:
        logger.warning("Tightening permissions on %s (were %o)", folder, mode)
        os.chmod(folder, 0o700)


def _check_file(path: Path) -> None:
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        logger.warning("Tightening permissions on %s (were %o)", path, mode)
        os.chmod(path, 0o600)


def _new_pem() -> bytes:
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def ensure_key(push_dir: Path | None = None) -> Path:
    """The key file, made now if there isn't one yet (safe across processes)."""
    path = key_path(push_dir)
    _secure_dir(path.parent)
    if path.exists():
        _check_file(path)
        return path
    fd, temp = tempfile.mkstemp(prefix=".vapid-", dir=path.parent)   # mode 0600
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(_new_pem())
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temp, path)
            logger.info("Made the push notification key: %s", path)
        except FileExistsError:
            pass   # another worker made it first; use theirs
    finally:
        os.unlink(temp)
    _check_file(path)
    return path


def load(push_dir: Path | None = None) -> Vapid02:
    key = serialization.load_pem_private_key(ensure_key(push_dir).read_bytes(), password=None)
    return Vapid02(key)


def public_key(push_dir: Path | None = None) -> str:
    """The applicationServerKey browsers subscribe with (base64url, no padding)."""
    raw = load(push_dir).public_key.public_bytes(serialization.Encoding.X962,
                                                 serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
