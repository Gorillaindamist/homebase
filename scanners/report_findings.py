#!/usr/bin/env python3
"""Send one scan's findings to Homebase's Automation tab.

Example pipeline (a template to adapt):

    Ansible scan -> facts on disk -> local AI (llm-prompt.md) -> findings JSON
                 -> this script -> POST /api/automation/report

Standard library only, so it runs on the Ansible server as is.

    export HOMEBASE_URL=http://homebase:8080 HOMEBASE_API_KEY=hb_...   # the local AI's key
    ./report_findings.py findings.json --source ansible --owner admin
    ./report_findings.py findings.json --dry-run      # print what would be sent
    local-ai ... | ./report_findings.py -             # read from stdin

Input: a JSON list of findings, or {"findings": [...]}. The local AI's raw
answer is fine too: ```json fences and text around the JSON are ignored.
Each finding:

    {"host": "pve2", "check": "disk_usage:/var", "severity": "critical",
     "title": "...", "details": "...", "recommendation": "..."}

`fingerprint` defaults to "host:check" and is what keeps one card per issue
across runs, so `check` must be named the same way every week (see the check
list in llm-prompt.md).

Only findings at or above --min-severity are sent (default: high). The report
is "complete" (everything this source currently sees), so open cards whose
finding isn't in it get a "no longer reported" comment. Use --partial when
sending only part of a scan.
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

SEVERITIES = ["critical", "high", "medium", "low"]
# Words local models tend to use instead of the four allowed severities.
SEVERITY_ALIASES = {"crit": "critical", "severe": "critical", "urgent": "critical",
                    "important": "high", "warning": "medium", "warn": "medium",
                    "moderate": "medium", "info": "low", "minor": "low"}
TITLE_MAX = 200
DESCRIPTION_MAX = 5000


def extract_json(text: str):
    """The JSON value in `text`, tolerating markdown fences and chatter around it."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    starts = [i for i in (text.find("["), text.find("{")) if i >= 0]
    if not starts:
        raise ValueError("no JSON found in the input")
    start = min(starts)
    end = max(text.rfind("]"), text.rfind("}"))
    return json.loads(text[start:end + 1])


def slug(value: str) -> str:
    return re.sub(r"\s+", "_", str(value).strip().lower())


def normalize(raw, index: int, warnings: list):
    """One finding in the API's shape, or None (with a warning) if unusable."""
    if not isinstance(raw, dict):
        warnings.append(f"#{index}: not an object, skipped")
        return None
    severity = slug(raw.get("severity", ""))
    severity = SEVERITY_ALIASES.get(severity, severity)
    if severity not in SEVERITIES:
        warnings.append(f"#{index}: unknown severity {raw.get('severity')!r}, skipped")
        return None
    host, check = raw.get("host"), raw.get("check")
    fingerprint = raw.get("fingerprint") or (f"{slug(host)}:{slug(check)}" if host and check else None)
    if not fingerprint:
        warnings.append(f"#{index}: needs a fingerprint, or host and check, skipped")
        return None
    title = str(raw.get("title") or f"{check} on {host}").strip()
    if host and str(host).lower() not in title.lower():
        title = f"[{host}] {title}"
    parts = []
    if raw.get("details"):
        parts.append(str(raw["details"]).strip())
    if raw.get("recommendation"):
        parts.append("Recommended fix: " + str(raw["recommendation"]).strip())
    parts.append(f"Host: {host or '-'} · Check: {check or '-'} · Fingerprint: {fingerprint}")
    finding = {
        "fingerprint": str(fingerprint)[:200],
        "title": title[:TITLE_MAX],
        "severity": severity,
        "description": "\n\n".join(parts)[:DESCRIPTION_MAX],
    }
    if raw.get("due_date"):
        finding["due_date"] = raw["due_date"]
    return finding


def build_report(data, args, warnings: list) -> dict:
    items = data.get("findings") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("expected a list of findings, or an object with a 'findings' list")
    threshold = SEVERITIES.index(args.min_severity)
    findings, seen = [], set()
    for index, raw in enumerate(items):
        finding = normalize(raw, index, warnings)
        if finding is None:
            continue
        if SEVERITIES.index(finding["severity"]) > threshold:
            continue
        if finding["fingerprint"] in seen:
            warnings.append(f"#{index}: duplicate fingerprint {finding['fingerprint']!r}, skipped")
            continue
        seen.add(finding["fingerprint"])
        findings.append(finding)
    report = {"source": args.source, "findings": findings, "complete": not args.partial,
              "remind_after_days": args.remind_after_days or None}
    if args.owner:
        report["owner"] = args.owner
    if args.category:
        report["category"] = args.category
    return report


def send(report: dict) -> dict:
    url = os.environ.get("HOMEBASE_URL", "").rstrip("/")
    key = os.environ.get("HOMEBASE_API_KEY", "")
    if not url or not key:
        raise SystemExit("Set HOMEBASE_URL and HOMEBASE_API_KEY (the local AI's key).")
    request = urllib.request.Request(
        url + "/api/automation/report", data=json.dumps(report).encode(), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            detail = json.load(exc).get("error")
        except Exception:
            detail = exc.reason
        raise SystemExit(f"Homebase rejected the report (HTTP {exc.code}): {detail}")
    except urllib.error.URLError as exc:
        raise SystemExit(f"Could not reach {url}: {exc.reason}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("file", help="findings JSON file, or - for stdin")
    parser.add_argument("--source", default="ansible", help="scanner name; fingerprints are unique per source")
    parser.add_argument("--owner", default="", help="username told about new, reopened and reminded findings (cards become theirs when they accept them)")
    parser.add_argument("--category", default="", help="existing category for new cards (default on the board: Security)")
    parser.add_argument("--min-severity", default="high", choices=SEVERITIES)
    parser.add_argument("--remind-after-days", type=int, default=30, help="0 turns reminders off")
    parser.add_argument("--partial", action="store_true", help="don't flag open cards missing from this report")
    parser.add_argument("--dry-run", action="store_true", help="print the report instead of sending it")
    args = parser.parse_args()

    text = sys.stdin.read() if args.file == "-" else open(args.file, encoding="utf-8").read()
    warnings: list = []
    report = build_report(extract_json(text), args, warnings)
    for warning in warnings:
        print("warning:", warning, file=sys.stderr)
    if args.dry_run:
        print(json.dumps(report, indent=2))
        return
    result = send(report)
    summary = ", ".join(f"{key} {len(ids)}" for key, ids in result.items()
                        if isinstance(ids, list) and ids)
    print(f"{args.source}: sent {len(report['findings'])} findings -> {summary or 'nothing changed'}")


if __name__ == "__main__":
    main()
