"""The certificate for the optional built-in HTTPS (HTTPS_PORT, see config.py).

Everything is in the "https" folder next to the database, so in Docker it is on
the data volume and survives updates:

    own.crt, own.key            the owner's, from Settings → HTTPS or docker cp; used if present
    own-ca.crt                  optional: who signed own.crt, for AIs to trust
    ca.crt, ca.key              optional: Homebase's own CA (Settings → HTTPS → Make a
                                certificate phones can trust), limited to HTTPS_HOSTS
                                (the names it may vouch for are in ca.crt itself)
    homebase.crt, homebase.key  made here when there is no own.*: signed by the CA if
                                there is one, otherwise self-signed
    homebase.hosts              what homebase.crt was made for (names, and which CA)
    request.csr, request.key    a signing request waiting for its certificate
    active.*                    copies of what is being served

prepare() runs once at startup, before the web server's workers exist (see
serve.py). gunicorn reads its certificate files again for every connection, so it
only gets the active.* copies: changing the others has no effect until a restart.
"""

import contextlib
import fcntl
import hashlib
import ipaddress
import logging
import os
import re
import ssl
import subprocess
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

logger = logging.getLogger("homebase")

# Apple devices refuse certificates that are valid for longer than this.
VALID_DAYS = 825
# Homebase's own CA lasts much longer: phones and AIs install it once, and every
# renewal of the server's certificate is signed by the same CA.
CA_VALID_DAYS = 3650
RENEW_WITHIN_SECONDS = 30 * 24 * 3600
ALWAYS_HOSTS = ("localhost", "127.0.0.1", "::1")

_HOSTNAME = re.compile(r"(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*\.?")

_CERTIFICATE = re.compile(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", re.S)
_KEY = re.compile(r"-----BEGIN ((?:[A-Z]+ )*PRIVATE KEY)-----.+?-----END \1-----", re.S)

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

# Homebase's own CA. A phone can only be told to trust a CA, so this is what
# makes the built-in HTTPS work for phone notifications. Name constraints limit
# it to this server's addresses: even someone with its key can't vouch for any
# other site to a device that trusts it.
_CA_CONFIG = """\
[req]
distinguished_name = name
x509_extensions = extensions
prompt = no
[name]
CN = {common_name}
O = Homebase
[extensions]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign, cRLSign
subjectKeyIdentifier = hash
nameConstraints = critical, {permitted}
"""

_SIGNED_EXTENSIONS = """\
[extensions]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
subjectAltName = {names}
"""

_REQUEST_CONFIG = """\
[req]
distinguished_name = name
req_extensions = extensions
prompt = no
[name]
CN = {common_name}
[extensions]
subjectAltName = {names}
"""


class CertificateError(Exception):
    """HTTPS can't start; the text says what to fix."""


def subject_alt_names(hosts: str, always: tuple = ALWAYS_HOSTS) -> list[str]:
    """["DNS:localhost", "IP:192.168.1.50", ...] from a comma-separated setting."""
    names = []
    for host in [*always, *hosts.split(",")]:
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


def _generate_signed(folder: Path, names: str, marker: str) -> None:
    """homebase.crt signed by Homebase's own CA (ca.crt, ca.key)."""
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        new = Path(temporary)
        (new / "extensions.cnf").write_text(_SIGNED_EXTENSIONS.format(names=", ".join(names.split(","))))
        result = _openssl(
            "req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-noenc",
            "-subj", "/CN=Homebase", "-keyout", str(new / "homebase.key"), "-out", str(new / "request.csr"))
        if result.returncode == 0:
            result = _openssl(
                "x509", "-req", "-in", str(new / "request.csr"), "-CA", str(folder / "ca.crt"),
                "-CAkey", str(folder / "ca.key"), "-set_serial", "0x" + os.urandom(16).hex(),
                "-days", str(VALID_DAYS), "-sha256", "-extfile", str(new / "extensions.cnf"),
                "-extensions", "extensions", "-out", str(new / "homebase.crt"))
        if result.returncode != 0:
            raise CertificateError("Could not make the HTTPS certificate: " + result.stderr.strip())
        os.chmod(new / "homebase.key", 0o600)
        (new / "homebase.hosts").write_text(marker + "\n")
        (folder / "homebase.hosts").unlink(missing_ok=True)
        for name in ("homebase.key", "homebase.crt", "homebase.hosts"):
            os.replace(new / name, folder / name)


# A name constraint only limits names of its own kind (RFC 5280 4.2.1.10), so a
# CA for IP addresses alone must also be kept from vouching for any host name,
# and the other way round. .invalid is reserved and never resolves (RFC 6761).
_NO_HOST_NAME = "invalid"
_EVERY_ADDRESS = ("0.0.0.0/0.0.0.0", "::/::")


def _permitted(names: list[str]) -> str:
    """nameConstraints for exactly these names (an IP as a single-address range), and nothing else of either kind."""
    permitted = []
    for name in names:
        kind, _, value = name.partition(":")
        if kind == "IP":
            address = ipaddress.ip_address(value)
            mask = ipaddress.ip_network(f"{address}/{address.max_prefixlen}").netmask
            permitted.append(f"permitted;IP:{address}/{mask}")
        else:
            permitted.append(f"permitted;DNS:{value}")
    if not any(name.startswith("DNS:") for name in names):
        permitted.append(f"permitted;DNS:{_NO_HOST_NAME}")
    if not any(name.startswith("IP:") for name in names):
        permitted.extend(f"excluded;IP:{every}" for every in _EVERY_ADDRESS)
    return ", ".join(permitted)


def _constraints(crt: Path) -> dict[str, list[str]]:
    """{"Permitted": [...], "Excluded": [...]}, each like "DNS:homebase.lan" or "IP:192.168.1.50/255.255.255.255"."""
    found = {"Permitted": [], "Excluded": []}
    section = None
    for line in _openssl("x509", "-in", str(crt), "-noout", "-ext", "nameConstraints").stdout.splitlines():
        line = line.strip()
        if line.rstrip(":") in found:
            section = line.rstrip(":")
        elif section and line.startswith(("DNS:", "IP:")):
            found[section].append(line)
    return found


def _limits_both_kinds(constraints: dict[str, list[str]]) -> bool:
    """Whether the CA can't vouch for any host name or address outside its own (older CAs could)."""
    permitted, excluded = constraints["Permitted"], constraints["Excluded"]
    every = set()
    for line in excluded:
        if line.startswith("IP:"):
            with contextlib.suppress(ValueError):
                address, _, mask = line[3:].partition("/")
                if int(ipaddress.ip_address(mask)) == 0:
                    every.add(ipaddress.ip_address(address).version)
    return (any(line.startswith("DNS:") for line in permitted)
            and (any(line.startswith("IP:") for line in permitted) or every == {4, 6}))


def _ca_names(hosts: str) -> str:
    """What Homebase's own CA vouches for: only HTTPS_HOSTS, never localhost."""
    return ",".join(subject_alt_names(hosts, always=()))


def _make_ca(folder: Path, names: str) -> None:
    first = names.split(",")[0].partition(":")[2]
    settings = _CA_CONFIG.format(common_name=f"Homebase CA for {first}"[:64],
                                 permitted=_permitted(names.split(",")))
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        new = Path(temporary)
        (new / "ca.cnf").write_text(settings)
        result = _openssl(
            "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-noenc",
            "-days", str(CA_VALID_DAYS), "-config", str(new / "ca.cnf"),
            "-keyout", str(new / "ca.key"), "-out", str(new / "ca.crt"))
        if result.returncode != 0:
            raise CertificateError("Could not make the CA: " + result.stderr.strip())
        os.chmod(new / "ca.key", 0o600)
        # A run interrupted between the two leaves a key that doesn't match the
        # certificate, which counts as no CA (see _ca_covers).
        for name in ("ca.key", "ca.crt"):
            os.replace(new / name, folder / name)


def _ca_covers(folder: Path) -> str | None:
    """The names Homebase's own CA may vouch for, read from its certificate; None without a usable CA.

    Read from the certificate itself, so restoring ca.crt and ca.key from a
    backup is all it takes.
    """
    crt, key = folder / "ca.crt", folder / "ca.key"
    if not (crt.exists() and key.exists()):
        return None
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(crt, key)
    except (OSError, ValueError):
        return None
    names = []
    for line in _constraints(crt)["Permitted"]:
        kind, _, value = line.partition(":")
        if kind == "DNS" and value.lower() != _NO_HOST_NAME:
            names.append(f"DNS:{value.lower()}")
        elif kind == "IP":
            with contextlib.suppress(ValueError):
                names.append(f"IP:{ipaddress.ip_address(value.partition('/')[0])}")
    return ",".join(names) or None


def _ca_fits(folder: Path, covers: str | None, names: str) -> bool:
    """Whether the CA there vouches for exactly these names and nothing else."""
    return _same_names(covers, names) and _limits_both_kinds(_constraints(folder / "ca.crt"))


def _same_names(a: str | None, b: str) -> bool:
    return a is not None and set(a.split(",")) == set(b.split(","))


def _has_ca(folder: Path) -> bool:
    return _ca_covers(folder) is not None


def _check_pair(cert: Path, key: Path, cert_name: str = "", key_name: str = "") -> None:
    """Fail now with a clear message, not on every connection."""
    cert_name, key_name = cert_name or str(cert), key_name or str(key)

    def no_password():
        raise CertificateError(f"{key_name} has a password. Remove it from the key first.")
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key, password=no_password)
    except PermissionError:
        raise CertificateError(f"The app isn't allowed to read {cert_name} or {key_name}.") from None
    except (OSError, ValueError) as error:   # ssl.SSLError is an OSError
        raise CertificateError(f"{cert_name} and {key_name} can't be used together: {error}") from None


# ---------------------------------------------------------------------------
# At startup
# ---------------------------------------------------------------------------

def _choose(folder: Path, hosts: str) -> tuple[Path, Path, Path]:
    """(certificate, key, what clients should trust), made first if needed."""
    own = folder / "own.crt", folder / "own.key"
    if any(path.exists() for path in own):
        for path in own:
            if not path.exists():
                raise CertificateError(f"{path} is missing. Add it, or remove the other own.* file.")
        logger.info("HTTPS: using your own certificate, %s", own[0])
        return *own, folder / "own-ca.crt"

    cert, key = folder / "homebase.crt", folder / "homebase.key"
    covers = _ca_covers(folder)
    if covers is not None:
        names = _ca_names(hosts)
        if not names:
            raise CertificateError("Homebase's own CA needs the board's addresses: set HTTPS_HOSTS in .env, "
                                   "or delete ca.* in the https folder to go back to the self-signed certificate.")
        if not _ca_fits(folder, covers, names):
            # Its name constraints can't cover the new addresses, or (made by an
            # older Homebase) don't keep it from vouching for other sites.
            why = "HTTPS_HOSTS changed" if not _same_names(covers, names) else "the old CA wasn't limited enough"
            _make_ca(folder, names)
            logger.warning("%s, so Homebase made a new CA for %s. Phones and AIs must "
                           "install it again (Settings → HTTPS → Download CA certificate).", why, names)
        marker = f"{names}|ca:{_fingerprint((folder / 'ca.crt').read_text())}"
        if not _still_good(cert, key, folder / "homebase.hosts", marker):
            _generate_signed(folder, names, marker)
            logger.info("HTTPS: made a new certificate for %s, signed by Homebase's own CA", names)
        return cert, key, folder / "ca.crt"

    names = ",".join(subject_alt_names(hosts))
    if not _still_good(cert, key, folder / "homebase.hosts", names):
        _generate(folder, names)
        logger.info("HTTPS: made a new self-signed certificate for %s", names)
    if not hosts.strip():
        logger.warning("HTTPS_HOSTS is empty, so the certificate only names this machine (localhost).")
    return cert, key, cert


def _replace(path: Path, text: str) -> None:
    """Write a file readable only by the app, completely or not at all."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(text)
    os.replace(temporary, path)


def prepare(folder: Path, hosts: str) -> tuple[Path, Path]:
    """The (certificate, key) to serve until the next start."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    cert, key, trust = _choose(folder, hosts)
    _check_pair(cert, key)
    _replace(folder / "active.crt", cert.read_text())
    _replace(folder / "active.key", key.read_text())
    _replace(folder / "active-trust.crt", _blocks(trust))
    logger.info("HTTPS: certificate SHA-256 fingerprint %s", _fingerprint(cert.read_text()))
    return folder / "active.crt", folder / "active.key"


# ---------------------------------------------------------------------------
# For Settings → HTTPS
# ---------------------------------------------------------------------------

def _blocks(path: Path) -> str:
    """The certificates in a file and nothing else (never a key), or ""."""
    try:
        return "".join(block + "\n" for block in _CERTIFICATE.findall(path.read_text()))
    except (OSError, ValueError):
        return ""


def _fingerprint(pem: str) -> str:
    """Of the first certificate in the text: the server's own, in a chain."""
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(_CERTIFICATE.search(pem)[0])).hexdigest()
    return ":".join(re.findall("..", digest.upper()))


def active(folder: Path) -> dict | None:
    """What is being served; read once at startup (see app.py)."""
    chain = _blocks(folder / "active.crt")
    if not chain:
        return None
    expires = _openssl("x509", "-in", str(folder / "active.crt"), "-noout", "-enddate",
                       "-dateopt", "iso_8601").stdout.strip().partition("=")[2]
    own = chain != _blocks(folder / "homebase.crt")
    trust = _blocks(folder / "active-trust.crt")
    return {"own": own, "chain": chain, "fingerprint": _fingerprint(chain), "expires": expires[:10],
            # Signed by Homebase's own CA, which phones can be told to trust.
            "ca": not own and bool(trust) and trust != chain,
            # For AIs and scripts. Empty with an own certificate without its CA.
            "trust": trust}


def expiry_notice(running: dict, today: date | None = None) -> str | None:
    """Which reminder is due, "30", "7" or "0" (expired), or None.

    Counts whole days from the expiry date, so "30" never starts before a restart
    would renew a self-signed certificate (RENEW_WITHIN_SECONDS).
    """
    today = today or datetime.now(timezone.utc).date()
    days = (date.fromisoformat(running["expires"]) - today).days
    if days < 0:
        return "0"
    return "7" if days < 7 else "30" if days < 30 else None


def describe(folder: Path, running: dict) -> dict:
    """For the browser: what is served, and whether a restart would change it."""
    own = (folder / "own.crt").exists()
    has_ca = _has_ca(folder)
    trust = _blocks(folder / ("own-ca.crt" if own else "ca.crt" if has_ca else "homebase.crt"))
    if own:
        chain = _blocks(folder / "own.crt")
    elif has_ca != running["ca"]:
        chain = None      # a restart makes a new certificate
    else:
        chain = _blocks(folder / "homebase.crt")
    return {
        "own": running["own"], "fingerprint": running["fingerprint"], "expires": running["expires"],
        "ca": running["ca"],
        # Homebase's own CA, if one is made (used once no own certificate is installed).
        "ca_made": has_ca,
        "ca_fingerprint": _fingerprint(_blocks(folder / "ca.crt")) if has_ca else None,
        "expires_soon": expiry_notice(running) is not None,
        "can_download": bool(running["trust"]),
        "own_installed": own,
        "request_waiting": (folder / "request.csr").exists(),
        "restart_needed": (chain, trust) != (running["chain"], running["trust"]),
    }


@contextlib.contextmanager
def _locked(folder: Path):
    """One change at a time, across gunicorn's workers and threads."""
    with open(folder / ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def signing_request(folder: Path, hosts: str) -> str:
    """A request for the owner's CA to sign. Its key never leaves this folder.

    The same request is returned until its certificate is installed or
    HTTPS_HOSTS changes, so downloading it twice can't invalidate the first.
    """
    names = subject_alt_names(hosts, always=())
    if not names:
        raise CertificateError("Set HTTPS_HOSTS in .env first: the certificate needs the board's addresses.")
    common_name = names[0].partition(":")[2]
    settings = _REQUEST_CONFIG.format(names=", ".join(names),
                                      common_name=common_name if len(common_name) <= 64 else "Homebase")
    csr, key, made_for = (folder / f"request.{end}" for end in ("csr", "key", "cnf"))
    with _locked(folder):
        if not (csr.exists() and key.exists() and made_for.exists() and made_for.read_text() == settings):
            with tempfile.TemporaryDirectory(dir=folder) as temporary:
                new = Path(temporary)
                (new / "request.cnf").write_text(settings)
                result = _openssl(
                    "req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-noenc",
                    "-config", str(new / "request.cnf"),
                    "-keyout", str(new / "request.key"), "-out", str(new / "request.csr"))
                if result.returncode != 0:
                    raise CertificateError("Could not make the signing request: " + result.stderr.strip())
                os.chmod(new / "request.key", 0o600)
                made_for.unlink(missing_ok=True)
                for path in (key, csr, made_for):
                    os.replace(new / path.name, path)
        return csr.read_text()


def _check_covers(cert: Path, host: str) -> None:
    try:
        ipaddress.ip_address(host)
        check = "-checkip"
    except ValueError:
        check = "-checkhost"
    # Without this line openssl would accept the common name, which browsers ignore.
    names = _openssl("x509", "-in", str(cert), "-noout", "-ext", "subjectAltName").stdout
    if not names.strip() or "does match" not in _openssl("x509", "-in", str(cert), "-noout", check, host).stdout:
        raise CertificateError(f"The certificate isn't valid for {host}, the address you're using now.")


def _signed_by(ca: Path, cert: Path) -> bool:
    # The other certificates in cert's file may be the links between the two.
    return _openssl("verify", "-no-CApath", "-no-CAstore", "-CAfile", str(ca), "-untrusted", str(cert),
                    "-purpose", "sslserver", str(cert)).returncode == 0


def install(folder: Path, host: str, certificate: str, key: str = "", ca: str = "") -> dict:
    """Check the owner's certificate and keep it for the next start.

    Without a key it must belong to the signing request, or to the certificate
    installed before (a renewal). Nothing is changed unless every check passes.
    """
    chain = "".join(block + "\n" for block in _CERTIFICATE.findall(certificate))
    if not chain:
        raise CertificateError("The certificate file must be in PEM (Base-64) format, "
                               "starting with -----BEGIN CERTIFICATE-----.")
    if key and not _KEY.search(key):
        raise CertificateError("The key file must be a private key in PEM format.")
    ca_chain = "".join(block + "\n" for block in _CERTIFICATE.findall(ca))
    if ca and not ca_chain:
        raise CertificateError("The CA certificate file must be in PEM (Base-64) format.")

    with _locked(folder), tempfile.TemporaryDirectory(dir=folder) as temporary:
        new_cert, new_key, new_ca = (Path(temporary) / name for name in ("crt", "key", "ca"))
        _replace(new_cert, chain)
        if key:
            _replace(new_key, _KEY.search(key)[0] + "\n")
            _check_pair(new_cert, new_key, "The certificate", "the key")
        else:
            for saved in (folder / "request.key", folder / "own.key"):
                with contextlib.suppress(CertificateError):
                    if saved.exists():
                        _check_pair(new_cert, saved)
                        _replace(new_key, saved.read_text())
                        break
            else:
                raise CertificateError("This certificate doesn't belong to the signing request from this "
                                       "server. Add its private key, or sign the request again.")

        if _openssl("x509", "-in", str(new_cert), "-noout", "-checkend", "0").returncode != 0:
            raise CertificateError("The certificate has expired.")
        _check_covers(new_cert, host)
        if ca_chain:
            _replace(new_ca, ca_chain)
            if not _signed_by(new_ca, new_cert):
                raise CertificateError("The certificate can't be verified with that CA certificate. If there are "
                                       "intermediate certificates, add them to the end of the certificate file.")
        elif (folder / "own-ca.crt").exists() and _signed_by(folder / "own-ca.crt", new_cert):
            _replace(new_ca, _blocks(folder / "own-ca.crt"))   # a renewal from the same CA

        # The certificate goes last: a start in the middle of this stops with a
        # message and is tried again, and never serves a mismatched pair.
        (folder / "own.crt").unlink(missing_ok=True)
        os.replace(new_key, folder / "own.key")
        if new_ca.exists():
            os.replace(new_ca, folder / "own-ca.crt")
        else:
            (folder / "own-ca.crt").unlink(missing_ok=True)
        os.replace(new_cert, folder / "own.crt")
        for end in ("cnf", "csr", "key"):
            (folder / f"request.{end}").unlink(missing_ok=True)
    return {"fingerprint": _fingerprint(chain)}


def make_ca(folder: Path, hosts: str) -> str:
    """Make Homebase's own CA; the next start serves a certificate it signed. Returns its fingerprint.

    Kept if one already exists for these addresses, so phones that installed it
    keep working.
    """
    names = _ca_names(hosts)
    if not names:
        raise CertificateError("Set HTTPS_HOSTS in .env first: the CA may only vouch for the board's addresses.")
    with _locked(folder):
        if (folder / "own.crt").exists():
            raise CertificateError("Your own certificate is installed. Switch back from it first.")
        if not _ca_fits(folder, _ca_covers(folder), names):
            _make_ca(folder, names)
        return _fingerprint((folder / "ca.crt").read_text())


def remove_ca(folder: Path) -> bool:
    """Back to the self-signed certificate at the next start; the CA's key is deleted."""
    with _locked(folder):
        found = _has_ca(folder)
        for name in ("ca.crt", "ca.key", "homebase.hosts"):
            (folder / name).unlink(missing_ok=True)
    return found


def der(pem: str) -> bytes:
    """The first certificate in the text, in the binary form phones install."""
    return ssl.PEM_cert_to_DER_cert(_CERTIFICATE.search(pem)[0])


def remove_own(folder: Path) -> bool:
    """Back to the self-signed certificate at the next start."""
    with _locked(folder):
        found = (folder / "own.crt").exists()
        for name in ("own.crt", "own.key", "own-ca.crt"):
            (folder / name).unlink(missing_ok=True)
    return found
