"""The certificate for the optional built-in HTTPS (HTTPS_PORT, see config.py).

Everything is in the "https" folder next to the database, so in Docker it is on
the data volume and survives updates:

    own.crt, own.key            put there by the owner; always used if present
    homebase.crt, homebase.key  self-signed, made here when there is no own.*
    homebase.hosts              the names homebase.crt was made for

Runs once at startup, before the web server's workers exist (see serve.py).
"""

import hashlib
import ipaddress
import logging
import os
import re
import ssl
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger("homebase")

# Apple devices refuse certificates that are valid for longer than this.
VALID_DAYS = 825
RENEW_WITHIN_SECONDS = 30 * 24 * 3600
ALWAYS_HOSTS = ("localhost", "127.0.0.1", "::1")

_HOSTNAME = re.compile(r"(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*\.?")

# Not a certificate authority: trusting it on a device must not let this
# server's key vouch for other sites.
_OPENSSL_CONFIG = """\
[req]
distinguished_name = name
x509_extensions = extensions
prompt = no
[name]
CN = Homebase
[extensions]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
subjectAltName = {names}
"""


class CertificateError(Exception):
    """HTTPS can't start; the text says what to fix."""


def subject_alt_names(hosts: str) -> list[str]:
    """["DNS:localhost", "IP:192.168.1.50", ...] from a comma-separated setting."""
    names = []
    for host in [*ALWAYS_HOSTS, *hosts.split(",")]:
        host = host.strip()
        if not host:
            continue
        try:
            name = f"IP:{ipaddress.ip_address(host.strip('[]'))}"
        except ValueError:
            # The second check catches mistyped addresses such as 192.168.1.500.
            if not _HOSTNAME.fullmatch(host) or re.fullmatch(r"[0-9.]+", host):
                raise CertificateError(
                    f"HTTPS_HOSTS: {host!r} is not an IP address or host name. Use only "
                    "addresses separated by commas, without https:// or a port."
                ) from None
            name = f"DNS:{host.rstrip('.').lower()}"
        if name not in names:
            names.append(name)
    return names


def _openssl(*args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["openssl", *args], capture_output=True, text=True)
    except FileNotFoundError:
        raise CertificateError("HTTPS needs the openssl command, which isn't installed.") from None


def _still_good(cert: Path, key: Path, hosts_file: Path, names: str) -> bool:
    try:
        if not key.exists() or hosts_file.read_text().strip() != names:
            return False
    except OSError:
        return False
    return _openssl("x509", "-in", str(cert), "-noout",
                    "-checkend", str(RENEW_WITHIN_SECONDS)).returncode == 0


def _generate(folder: Path, names: str) -> None:
    # Made in a temporary folder (mode 700), then moved into place. The hosts
    # file goes last: without it, an interrupted run is simply done again.
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        new = Path(temporary)
        (new / "openssl.cnf").write_text(_OPENSSL_CONFIG.format(names=", ".join(names.split(","))))
        result = _openssl(
            "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
            "-noenc", "-days", str(VALID_DAYS), "-config", str(new / "openssl.cnf"),
            "-keyout", str(new / "homebase.key"), "-out", str(new / "homebase.crt"))
        if result.returncode != 0:
            raise CertificateError("Could not make the HTTPS certificate: " + result.stderr.strip())
        os.chmod(new / "homebase.key", 0o600)
        (new / "homebase.hosts").write_text(names + "\n")
        (folder / "homebase.hosts").unlink(missing_ok=True)
        for name in ("homebase.key", "homebase.crt", "homebase.hosts"):
            os.replace(new / name, folder / name)


def _check_pair(cert: Path, key: Path) -> None:
    """Fail now with a clear message, not on every connection."""
    def no_password():
        raise CertificateError(f"{key} has a password. Remove it from the key first.")
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key, password=no_password)
    except PermissionError:
        raise CertificateError(f"The app isn't allowed to read {cert} or {key}.") from None
    except (OSError, ValueError) as error:   # ssl.SSLError is an OSError
        raise CertificateError(f"{cert} and {key} can't be used together: {error}") from None


def to_share(folder: Path) -> dict | None:
    """The self-signed certificate for AIs and scripts to trust, or None.

    Only ever the public certificate. None when the owner brought their own:
    clients then need the certificate of whoever signed it, which isn't here.
    """
    if (folder / "own.crt").exists():
        return None
    try:
        pem = (folder / "homebase.crt").read_text()
        der = ssl.PEM_cert_to_DER_cert(pem)
    except (OSError, ValueError):
        return None
    digest = hashlib.sha256(der).hexdigest().upper()
    return {"pem": pem, "fingerprint": ":".join(re.findall("..", digest))}


def prepare(folder: Path, hosts: str) -> tuple[Path, Path]:
    """The (certificate, key) to serve, made first if needed."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    own = folder / "own.crt", folder / "own.key"
    if any(path.exists() for path in own):
        for path in own:
            if not path.exists():
                raise CertificateError(f"{path} is missing. Add it, or remove the other own.* file.")
        _check_pair(*own)
        logger.info("HTTPS: using your own certificate, %s", own[0])
        return own

    cert, key = folder / "homebase.crt", folder / "homebase.key"
    names = ",".join(subject_alt_names(hosts))
    if not _still_good(cert, key, folder / "homebase.hosts", names):
        _generate(folder, names)
        logger.info("HTTPS: made a new self-signed certificate for %s", names)
    _check_pair(cert, key)
    if not hosts.strip():
        logger.warning("HTTPS_HOSTS is empty, so the certificate only names this machine (localhost).")
    fingerprint = _openssl("x509", "-in", str(cert), "-noout", "-fingerprint", "-sha256").stdout
    logger.info("HTTPS: certificate SHA-256 fingerprint %s", fingerprint.strip().rpartition("=")[2])
    return cert, key
