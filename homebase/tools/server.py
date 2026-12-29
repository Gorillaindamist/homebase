"""Any machine: is it on? Or, with a port: does an application answer there?

It only connects, and never signs in. For the machine any answer counts, also "nothing here": only a machine that is on can refuse. Several
ports, because firewalls (Windows' by default) silently drop the ones they don't know.
"""

import socket
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

NAME = "Server"
SOURCES = ("server",)
RUNS = None
REPORTS = None
ADDRESS = "port"
WILL = ("Check that the machine answers on your network, by connecting to ports 22, 80, 443, 445 and 3389",
        "With a port: check that an application accepts connections there")
WONT = ("Sign in to it, or send it anything",
        "Notice an application that accepts connections but doesn't work")
SECRET = SECRET_HELP = ""
PORTS = (22, 80, 443, 445, 3389)
TIMEOUT = 3
TRIES = 3


def knock(host: str, port: int) -> str:
    """"Open", "Closed" (the machine refused), or "No answer"."""
    try:
        socket.create_connection((host, port), TIMEOUT).close()
        return "Open"
    except ConnectionRefusedError:
        return "Closed"
    except OSError:
        return "No answer"


def probe(host: str, port: int | None = None) -> dict[int, str]:
    """What each port answered: the last try, or the first good one. Good is an answer
    from any port, or with `port` a connection on that one."""
    ports = dict.fromkeys((*PORTS, port) if port else PORTS)
    answers = {}
    with ThreadPoolExecutor(len(ports)) as pool:
        for _ in range(TRIES):
            answers = dict(zip(ports, pool.map(lambda number: knock(host, number), ports)))
            if answers[port] == "Open" if port else is_up(answers):
                break
    return answers


def is_up(answers: dict[int, str]) -> bool:
    return any(answer != "No answer" for answer in answers.values())


def run(address: str, secret: str, folder: Path) -> tuple:
    """One round of checks; see homebase/tools/__init__.py. The address may end in a port."""
    bare_ipv6 = address.count(":") > 1 and not address.startswith("[")
    target = urlsplit(f"//[{address}]" if bare_ipv6 else f"//{address}")
    port = target.port
    answers = probe(target.hostname, port)
    up = is_up(answers)
    facts = [["Server", "Up" if up else "Down"], [f"Port {port}" if port else "SSH (port 22)", answers[port or 22]]]
    if port:
        facts.reverse()   # the window shows the application first
    found = None
    if not up:
        found = ("The machine doesn't answer", f"No answer on ports {', '.join(map(str, answers))} after {TRIES} tries.\n\n"
                 "Check that it is on and connected. If it is, its firewall may drop all of these: allow "
                 "one for Homebase's server.")
    elif port and answers[port] != "Open":
        found = (f"Nothing answers on port {port}", "The machine is on, but this port "
                 + ("refuses connections, so the application isn't running or listens somewhere else."
                    if answers[port] == "Closed" else
                    "doesn't answer. The application may be stuck, or a firewall drops the port for Homebase's server."))
    findings = [{"fingerprint": "up", "severity": "critical", "title": f"[{address}] {found[0]}",
                 "description": found[1]}] if found else []
    return {"server": {"findings": findings, "complete": True, "facts": facts}}, None
