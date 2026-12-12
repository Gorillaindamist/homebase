#!/usr/bin/env python3
"""Check a Pi-hole (version 6) and report problems to Homebase's Automation tab.

Run it every few minutes from a machine that is NOT the Pi-hole. Standard
library only; needs report_findings.py beside it.

    export HOMEBASE_URL=https://192.168.1.10:9443   # an IP address: names need DNS
    export HOMEBASE_API_KEY=hb_...
    export PIHOLE_PASSWORD=...                      # optional, an app password
    ./check_pihole.py 192.168.1.2 --owner admin
    ./check_pihole.py 192.168.1.2 --dry-run         # print what would be sent

DNS is tested by really asking the Pi-hole, so it works without the password.
With the password it also checks that blocking is on, the blocklists are fresh,
updates, and Pi-hole's own warnings, and reports each device it hasn't seen
before. These go out as separate sources, so a wrong password never hides
whether DNS works.

Devices already seen are kept in known-devices-<host>.txt in the current folder
(--known to change it). The first run fills it without reporting anything. Each
new device is reported once; delete its line to hear about it again.

Homebase's Systems page also gets the numbers (queries, blocklist size, version).

Cards close by themselves once the problem is gone, and Homebase adds a card if
these reports stop. One run checks one Pi-hole; run it again for a second one.
"""

import argparse
import json
import os
import re
import secrets
import socket
import struct
import time
import urllib.error
import urllib.request

import report_findings

TIMEOUT = 3
TRIES = 3
LISTS_MAX_AGE_DAYS = 14   # Pi-hole refreshes them weekly
NOERROR, NXDOMAIN = 0, 3
REPORT_MAX = 200          # findings Homebase takes in one report
MAC = re.compile(r"([0-9a-f]{2}:){5}[0-9a-f]{2}")


def finding(check: str, severity: str, title: str, description: str) -> dict:
    """Descriptions hold nothing that changes from run to run (ages, percentages):
    each change would add a comment to the card."""
    return {"fingerprint": check, "severity": severity, "title": title, "description": description}


# ------------------------------------------------------------------------ DNS

def ask(server: str, port: int, name: str):
    """The response code for an A lookup of `name`, or None without an answer."""
    question = b"".join(bytes([len(part)]) + part.encode() for part in name.split(".")) + b"\0"
    for _ in range(TRIES):
        query_id = secrets.randbelow(65536)
        packet = struct.pack(">6H", query_id, 0x0100, 1, 0, 0, 0) + question + struct.pack(">2H", 1, 1)
        try:
            family, kind, proto, _, address = socket.getaddrinfo(server, port, type=socket.SOCK_DGRAM)[0]
            with socket.socket(family, kind, proto) as sock:
                sock.settimeout(TIMEOUT)
                sock.connect(address)
                sock.send(packet)
                answer = sock.recv(4096)
        except OSError:
            continue
        if len(answer) >= 12 and struct.unpack(">H", answer[:2])[0] == query_id:
            return answer[3] & 0x0F
    return None


def check_dns(host: str, port: int, lookup: str) -> list:
    if ask(host, port, "pi.hole") is None:
        return [finding("dns", "critical", f"[{host}] Pi-hole is not answering DNS",
                        f"No answer to {TRIES} lookups. Devices that use only this Pi-hole have no working "
                        "internet.\n\nCheck that the machine is on and that Pi-hole runs: pihole status, or "
                        "docker ps. To get devices online meanwhile, set another DNS server on the router.")]
    # A new name every time: a cached answer would hide that the upstream is down.
    if ask(host, port, f"homebase-{secrets.token_hex(6)}.{lookup}") not in (NOERROR, NXDOMAIN):
        return [finding("upstream", "critical", f"[{host}] Pi-hole can't look up internet names",
                        f"Pi-hole answers, but lookups under {lookup} fail, so only names it has cached "
                        "still work.\n\nCheck the internet connection, then the upstream servers in "
                        "Pi-hole under Settings > DNS.")]
    return []


# ------------------------------------------------------------------------ API

def call(base: str, path: str, sid=None, method="GET", body=None):
    headers = {"Content-Type": "application/json"}
    if sid:
        headers["X-FTL-SID"] = sid
    request = urllib.request.Request(f"{base}/api/{path}", method=method, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
    with urllib.request.urlopen(request, timeout=10) as response:
        text = response.read()
    return json.loads(text) if text else None


def updates(version: dict) -> list:
    """What has a newer release, as "FTL v6.8 -> v6.9". In Docker only the image counts."""
    docker = version.get("docker") or {}
    if docker.get("local"):
        pairs = [("Docker image", docker["local"], docker.get("remote"))]
    else:
        pairs = [(label, ((version.get(key) or {}).get("local") or {}).get("version"),
                  ((version.get(key) or {}).get("remote") or {}).get("version"))
                 for key, label in (("core", "Core"), ("web", "Web"), ("ftl", "FTL"))]
    return [f"{label} {local} -> {remote}" for label, local, remote in pairs
            if local and remote and local != remote]


def read_api(base: str, password: str) -> dict:
    sid = call(base, "auth", method="POST", body={"password": password})["session"]["sid"]
    try:
        return {"blocking": call(base, "dns/blocking", sid),
                "summary": call(base, "stats/summary", sid),
                "version": call(base, "info/version", sid)["version"],
                "messages": call(base, "info/messages", sid)["messages"],
                "leases": call(base, "dhcp/leases", sid)["leases"],
                # Without the limits Pi-hole returns only the first few.
                "network": call(base, "network/devices?max_devices=9999&max_addresses=5", sid)["devices"]}
    finally:
        if sid:   # Pi-hole allows only a few sessions at once
            try:
                call(base, "auth", sid, method="DELETE")
            except (OSError, ValueError):
                pass


def judge(host: str, state: dict, now: float) -> list:
    """Findings from what the API said."""
    found = []
    blocking = state["blocking"]
    # A timer means someone paused it for a while and it comes back by itself.
    if blocking["blocking"] in ("disabled", "failed") and not blocking.get("timer"):
        found.append(finding("blocking", "high", f"[{host}] Pi-hole blocking is off",
                             f"Pi-hole reports blocking as {blocking['blocking']} with no timer to turn it "
                             "back on, so ads and trackers get through.\n\nTurn it on: pihole enable."))
    updated = state["summary"]["gravity"]["last_update"]
    if now - updated > LISTS_MAX_AGE_DAYS * 86400:
        when = time.strftime("%Y-%m-%d", time.gmtime(updated)) if updated else "never"
        found.append(finding("blocklists", "medium", f"[{host}] Pi-hole blocklists are out of date",
                             f"Last updated: {when}. They normally refresh every week.\n\n"
                             "Update them and look for errors: pihole -g."))
    newer = updates(state["version"])
    if newer:
        found.append(finding("updates", "low", f"[{host}] Pi-hole update available",
                             "\n".join(newer) + "\n\nUpdate with pihole -up, or pull the new image if it "
                             "runs in Docker. DNS stops for a moment while it restarts."))
    for kind in sorted({str(message["type"]) for message in state["messages"]}):
        found.append(finding(f"message:{kind}", "medium", f"[{host}] Pi-hole warning: {kind}",
                             "Pi-hole has a warning of this type. Read it under Tools > Pi-hole diagnosis, "
                             "and delete it there once handled: this card then closes by itself."))
    return found


def api_facts(state: dict, now: float) -> list:
    """What the Systems page shows. A number this Pi-hole doesn't give is left out."""
    blocking, summary, version = state["blocking"], state["summary"], state["version"]
    queries, gravity = summary.get("queries") or {}, summary["gravity"]
    status = {"enabled": "On", "disabled": "Off"}.get(blocking["blocking"], str(blocking["blocking"]).capitalize())
    if blocking["blocking"] == "disabled" and blocking.get("timer"):
        status = "Paused, comes back by itself"
    days = int((now - gravity["last_update"]) // 86400)
    updated = "never" if not gravity["last_update"] else "today" if days < 1 else f"{days} day{'s' * (days > 1)} ago"
    installed = (version.get("docker") or {}).get("local") or ((version.get("core") or {}).get("local") or {}).get("version")
    rows = [("Blocking", status), ("Blocklists updated", updated), ("Version", installed),
            ("Updates", "Available" if updates(version) else "Up to date")]
    for label, number, form in (("Domains blocked", gravity.get("domains_being_blocked"), "{:,}"),
                                ("Queries, last 24 hours", queries.get("total"), "{:,}"),
                                ("Queries blocked", queries.get("percent_blocked"), "{:.1f}%"),
                                ("Active devices", (summary.get("clients") or {}).get("active"), "{:,}")):
        rows.append((label, form.format(number) if isinstance(number, (int, float)) else None))
    return [[label, value] for label, value in rows if value]


def check_api(host: str, base: str, password: str) -> tuple:
    """(findings, devices, facts), with devices None when the API couldn't be read."""
    try:
        state = read_api(base, password)
        return judge(host, state, time.time()), devices(state), api_facts(state, time.time())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, urllib.error.HTTPError) and exc.code == 401:
            reason = "It refused the password (PIHOLE_PASSWORD)."
        elif isinstance(exc, urllib.error.HTTPError):
            reason = f"It answered HTTP {exc.code}. Versions before 6 don't have this API."
        else:
            reason = "It didn't answer as expected."
        return [finding("api", "high", f"[{host}] Can't read Pi-hole's status",
                        f"{reason} DNS is checked separately. Until this works, nobody is watching blocking, "
                        f"blocklists, updates, warnings and new devices.\n\nChecked: {base}/api")], None, []


# -------------------------------------------------------------------- devices

def devices(state: dict) -> dict:
    """Every device Pi-hole knows, by MAC address: {"name", "ip", "vendor", "dhcp"}.

    The network table also has devices that set their own address and never ask DHCP."""
    found = {}
    for device in state["network"]:
        ips = device.get("ips") or [{}]
        found[device["hwaddr"].lower()] = {
            "name": next((ip["name"] for ip in ips if ip.get("name")), ""),
            "ip": ips[0].get("ip") or "", "vendor": device.get("macVendor") or "", "dhcp": False}
    for lease in state["leases"]:
        mac = lease["hwaddr"].lower()
        name = "" if lease.get("name") in (None, "*") else lease["name"]
        found[mac] = {"vendor": "", **found.get(mac, {}), "ip": lease["ip"], "dhcp": True}
        found[mac]["name"] = name or found[mac].get("name", "")
    return {mac: device for mac, device in found.items()
            if MAC.fullmatch(mac) and mac != "00:00:00:00:00:00"}


def read_known(path: str) -> set:
    try:
        with open(path, encoding="utf-8") as file:
            return {line.split()[0].lower() for line in file if line.strip()}
    except FileNotFoundError:
        return set()


def add_known(path: str, seen: dict) -> None:
    with open(path, "a", encoding="utf-8") as file:
        for mac, device in seen.items():
            file.write(f"{mac}  {' '.join(device['name'].split())}".rstrip() + "\n")


def device_finding(host: str, mac: str, device: dict) -> dict:
    # Phones and laptops make up an address per network; the second hex digit gives it away.
    made_up = int(mac[:2], 16) & 2
    vendor = device["vendor"] or ("unknown: a private address, as phones and laptops use" if made_up else "unknown")
    return finding(f"device:{mac}", "medium", f"[{host}] New device: {(device['name'] or device['ip'] or mac)[:100]}",
                   f"Name: {device['name'][:200] or 'none given'}\nIP address: {device['ip'] or 'none'}\n"
                   f"MAC address: {mac}\nManufacturer: {vendor}\n"
                   f"Address from: {'DHCP' if device['dhcp'] else 'the device itself (not in the DHCP list)'}\n\n"
                   "Yours? Dismiss this card. If you don't recognize it, accept the card, find the device, and "
                   "change the Wi-Fi password if it doesn't belong. It is reported only once.")


# --------------------------------------------------------------------- report

def build_reports(args, password: str) -> tuple:
    """(reports to send, new devices to remember once they are sent)."""
    common = {"owner": args.owner, "close_fixed": True, "system": "Pi-hole", "address": args.host}
    if args.category:
        common["category"] = args.category
    dns = check_dns(args.host, args.port, args.lookup)
    down = any(f["fingerprint"] == "dns" for f in dns)
    reports = [{**common, "source": f"pihole-dns {args.host}", "findings": dns, "complete": not down,
                "expect_within": args.expect_within,
                "facts": [["DNS", "Not answering" if down else "Answering"],
                          ["Internet lookups", "Failing" if dns else "Working"]]}]
    if password and not down:   # one alert for a dead Pi-hole, not two
        found, seen, facts = check_api(args.host, args.api or f"http://{args.host}", password)
        reports.append({**common, "source": f"pihole {args.host}", "findings": found,
                        "complete": seen is not None, "facts": facts})
        if seen is None:
            return reports, {}
        known = read_known(args.known)
        new = {mac: device for mac, device in seen.items() if mac not in known}
        if known:
            new = dict(list(new.items())[:REPORT_MAX])   # any more come with the next run
        # Never complete: a device that leaves again still needs its review. The first run only remembers.
        # Sent without findings too, so cards still open count on the Systems page.
        reports.append({**common, "source": f"pihole-devices {args.host}", "complete": False,
                        "facts": [["Devices known", str(len(seen))]],
                        "findings": [device_finding(args.host, mac, device) for mac, device in new.items()]
                        if known else []})
        return reports, new
    return reports, {}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("host", help="the Pi-hole's IP address")
    parser.add_argument("--owner", default="", help="username who gets the alerts")
    parser.add_argument("--category", default="", help="existing category for new cards (default: Security)")
    parser.add_argument("--api", default="", help="Pi-hole's web address (default: http://<host>)")
    parser.add_argument("--port", type=int, default=53, help="DNS port (default: 53)")
    parser.add_argument("--lookup", default="example.com", help="domain for the internet lookup test")
    parser.add_argument("--expect-within", type=int, default=15,
                        help="minutes without a report before Homebase raises a card (default: 15)")
    parser.add_argument("--dry-run", action="store_true", help="print the reports instead of sending them")
    parser.add_argument("--known", default="", help="file of devices already seen "
                        "(default: known-devices-<host>.txt in the current folder)")
    args = parser.parse_args()
    args.known = args.known or f"known-devices-{args.host.replace(':', '-')}.txt"

    reports, new = build_reports(args, os.environ.get("PIHOLE_PASSWORD", ""))
    if args.dry_run:
        print(json.dumps(reports, indent=2))
        return
    for report in reports:
        result = report_findings.send(report)
        changed = ", ".join(f"{key} {len(ids)}" for key, ids in result.items()
                            if isinstance(ids, list) and ids and key != "unchanged")
        if changed:   # quiet when nothing happened, so cron doesn't mail every run
            print(f"{report['source']}: {changed}")
    if new:
        # Last, so a report that failed to send is tried again on the next run.
        first = not read_known(args.known)
        add_known(args.known, new)
        if first:
            print(f"Remembered {len(new)} devices in {args.known}; new ones are reported from now on.")


if __name__ == "__main__":
    main()
