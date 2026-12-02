"""scanners/report_findings.py: turning a local AI's answer into a report."""
import argparse
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    'report_findings', Path(__file__).resolve().parent.parent / 'scanners' / 'report_findings.py')
rf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rf)


def args(**over):
    base = dict(source='ansible', owner='spencer', category='', min_severity='high',
                remind_after_days=30, partial=False)
    return argparse.Namespace(**{**base, **over})


def test_extracts_json_from_chatty_fenced_answer():
    text = 'Here you go:\n```json\n[{"host": "a", "check": "x", "severity": "high"}]\n```\nDone.'
    assert rf.extract_json(text)[0]['host'] == 'a'
    assert rf.extract_json('Sure! [{"a": 1}] hope that helps')[0]['a'] == 1


def test_builds_fingerprints_filters_and_warns():
    warnings = []
    data = {'findings': [
        {'host': 'PVE2', 'check': 'Disk_Usage:/var', 'severity': 'Critical', 'title': '/var full'},
        {'host': 'nas', 'check': 'pending_updates:security', 'severity': 'important'},
        {'host': 'pi', 'check': 'uptime:reboot_required', 'severity': 'medium'},
        {'host': 'x', 'severity': 'high'},
        {'host': 'pve2', 'check': 'disk_usage:/var', 'severity': 'high'},
        {'host': 'y', 'check': 'z', 'severity': 'whatever'},
    ]}
    report = rf.build_report(data, args(), warnings)
    assert [f['fingerprint'] for f in report['findings']] == ['pve2:disk_usage:/var', 'nas:pending_updates:security']
    assert report['findings'][0]['title'] == '[PVE2] /var full'
    assert report['findings'][1]['severity'] == 'high'
    assert report['owner'] == 'spencer' and report['complete'] is True
    assert len(warnings) == 3   # missing check, duplicate, bad severity


def test_sample_file_is_valid(tmp_path):
    sample = Path(rf.__file__).with_name('sample-findings.json').read_text()
    report = rf.build_report(rf.extract_json(sample), args(min_severity='low', partial=True), [])
    assert len(report['findings']) == 4 and report['complete'] is False
