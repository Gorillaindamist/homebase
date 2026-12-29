"""A web address: does it give a good answer?

One GET, following redirects; the page itself isn't read. "Sign in first" (401, 403) is a
good answer: the application works. Certificates aren't checked, as machines at home often
make their own, and nothing secret is sent.
"""

import http.client
import socket
import ssl
import urllib.error
import urllib.request
from pathlib import Path

NAME = "Web address"
SOURCES = ("web",)
RUNS = None
REPORTS = None
ADDRESS = "url"
WILL = ("Open the address and look at the answer's status, following redirects",
        "Say when it doesn't answer, or answers with an error such as 404 or 500")
WONT = ("Sign in, or send it anything",
        "Read what the page says, or check its certificate")
SECRET = SECRET_HELP = ""
TIMEOUT = 5
TRIES = 3


def ask(url: str) -> tuple[int | None, str]:
    """(status, "") or (None, why there is no answer)."""
    tls = ssl._create_unverified_context()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=tls))
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "Homebase"}), timeout=TIMEOUT) as answer:
            return answer.status, ""
    except urllib.error.HTTPError as error:
        error.close()
        return error.code, ""
    except (OSError, http.client.HTTPException, ValueError) as error:
        why = getattr(error, "reason", error)
        if isinstance(why, socket.gaierror):
            return None, "Its name can't be looked up. Use an IP address, or check the DNS server Homebase uses."
        if isinstance(why, ConnectionRefusedError):
            return None, "The machine is on, but refuses connections there: the application isn't running, or uses another port."
        if isinstance(why, TimeoutError):
            return None, f"No answer within {TIMEOUT} seconds. The machine may be off, the application stuck, or a firewall in between."
        if isinstance(why, (http.client.HTTPException, ssl.SSLError)):
            return None, "Something answers, but not as a web page. Check http or https, and the port."
        return None, "The connection failed. Check the address, and that the machine is on."


def run(address: str, secret: str, folder: Path) -> tuple:
    """One round of checks; see homebase/tools/__init__.py."""
    for _ in range(TRIES):
        status, why = ask(address)
        good = status is not None and (status < 400 or status in (401, 403))
        if good:
            break
    findings = [] if good else [{
        "fingerprint": "web", "severity": "critical",
        "title": f"[{address}] " + ("There is no answer" if status is None else f"It answers with error {status}"),
        "description": why or f"The application is running, but this page gives HTTP error {status}. Its own log should say more."}]
    return {"web": {"findings": findings, "complete": True,
                    "facts": [["Page", "No answer" if status is None else f"{'Works' if good else 'Error'} ({status})"]]}}, None
