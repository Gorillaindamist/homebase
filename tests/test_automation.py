"""Automated findings: one card per issue across repeated scans, the review inbox,
reminders, reopen and dismiss."""
import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from helpers import admin_session, bearer
from homebase import config, database
from homebase.app import create_app
from homebase.features import automation
from homebase.features.auth import create_api_key


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    app = create_app(tmp_path / 'test.db')
    app.config['TESTING'] = True
    result = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
    assert result.exit_code == 0, result.output
    return app


def key_for(app, username):
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        user = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        return create_api_key(conn, user['id'], username)[0]
    finally:
        conn.close()


@pytest.fixture
def ctx(app):
    """client, admin key (the human), and the local AI's key (a regular user)."""
    client = app.test_client(use_cookies=False)
    admin = admin_session(app)
    created = client.post('/api/users', headers=bearer(admin),
                          json={'username': 'local-ai', 'password': 'a-secure-password', 'role': 'user'})
    assert created.status_code == 201
    return client, admin, key_for(app, 'local-ai')


def finding(fp='pve2:disk:/var', severity='critical', **extra):
    return {'fingerprint': fp, 'title': f'{fp} problem', 'severity': severity,
            'description': 'disk at 94%', **extra}


def report(client, key, findings, **extra):
    body = {'source': 'ansible', 'owner': 'admin', 'findings': findings, **extra}
    response = client.post('/api/automation/report', json=body, headers=bearer(key))
    assert response.status_code == 200, response.json
    return response.json


def run_at(app, findings, when, **extra):
    """Apply a report with a fake clock (for reminders)."""
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        actor = conn.execute("SELECT id FROM users WHERE username = 'local-ai'").fetchone()['id']
        clean = automation.validate_report(conn, {'source': 'ansible', 'owner': 'admin',
                                                  'findings': findings, **extra})
        return automation.apply_report(conn, clean, actor, now=when)
    finally:
        conn.close()


def card(client, key, card_id):
    return client.get(f'/api/cards/{card_id}', headers=bearer(key)).json


def comments(client, key, card_id):
    return [c['body'] for c in client.get(f'/api/cards/{card_id}/comments', headers=bearer(key)).json]


def bell(client, key):
    return client.get('/api/notifications', headers=bearer(key)).json


def test_new_finding_creates_one_card_waiting_for_review(ctx):
    client, admin, ai = ctx
    result = report(client, ai, [finding()])
    assert len(result['created']) == 1
    c = card(client, admin, result['created'][0])
    assert c['priority'] == 'high' and c['status'] == 'todo'
    assert c['owner_name'] == 'admin' and c['creator_name'] == 'local-ai'
    assert c['automation_source'] == 'ansible' and c['automation_severity'] == 'critical'
    assert c['automation_reviewed_at'] is None
    # Critical findings get a short default due date.
    assert c['due_date'] == (datetime.now(timezone.utc).date() + timedelta(days=3)).isoformat()
    # The owner hears about it on the bell.
    items = bell(client, admin)['items']
    assert items[0]['kind'] == 'automation' and items[0]['detail'] == 'critical'


def test_repeat_scan_does_not_duplicate_or_spam(ctx):
    client, admin, ai = ctx
    first = report(client, ai, [finding()])
    second = report(client, ai, [finding()])
    assert second['created'] == [] and second['unchanged'] == first['created']
    cards = [c for c in client.get('/api/cards', headers=bearer(admin)).json if c['automation_source']]
    assert len(cards) == 1
    assert comments(client, admin, first['created'][0]) == []


def test_changed_details_and_severity_update_the_card(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    result = report(client, ai, [finding(severity='medium', description='disk at 80%')])
    assert result['updated'] == [card_id]
    c = card(client, admin, card_id)
    assert c['description'] == 'disk at 80%' and c['priority'] == 'medium'
    assert c['automation_severity'] == 'medium'
    assert 'severity critical → medium' in comments(client, admin, card_id)[0]


def test_title_and_description_changes_are_silent(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    result = report(client, ai, [finding(title='pve2: /var 95% full', description='Scanned 06:00, 95%')])
    assert result['updated'] == [card_id] and result['unchanged'] == []
    c = card(client, admin, card_id)
    assert c['title'] == 'pve2: /var 95% full' and c['description'] == 'Scanned 06:00, 95%'
    assert comments(client, admin, card_id) == []
    assert [i['kind'] for i in bell(client, admin)['items']] == ['automation']


def test_same_fingerprint_in_another_source_is_separate(ctx):
    client, _admin, ai = ctx
    report(client, ai, [finding()])
    other = client.post('/api/automation/report', headers=bearer(ai),
                        json={'source': 'other-scanner', 'findings': [finding()]}).json
    assert len(other['created']) == 1


def test_missing_finding_gets_one_comment_and_is_not_closed(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    assert report(client, ai, [])['missing'] == [card_id]
    assert report(client, ai, [])['missing'] == []          # said once only
    assert card(client, admin, card_id)['status'] == 'todo'
    assert card(client, admin, card_id)['automation_missing_since'] is not None
    back = report(client, ai, [finding()])
    assert back['updated'] == [card_id]
    assert 'detected again' in comments(client, admin, card_id)[-1]


def test_partial_report_does_not_mark_others_missing(ctx):
    client, _admin, ai = ctx
    report(client, ai, [finding()])
    assert report(client, ai, [], complete=False)['missing'] == []


def test_done_card_reopens_into_the_inbox(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    client.post(f'/api/automation/cards/{card_id}/review', headers=bearer(admin))
    client.put(f'/api/cards/{card_id}', json={'status': 'done'}, headers=bearer(admin))
    # A done card that's missing from a scan is fine: no comment.
    assert report(client, ai, [])['missing'] == []
    assert report(client, ai, [finding()])['reopened'] == [card_id]
    c = card(client, admin, card_id)
    assert c['status'] == 'todo' and c['automation_reviewed_at'] is None
    assert 'Detected again' in comments(client, admin, card_id)[-1]


def test_reminder_after_a_month_then_a_month_later(app, ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    now = datetime.now(timezone.utc)
    assert run_at(app, [finding()], now + timedelta(days=10))['reminded'] == []
    assert run_at(app, [finding()], now + timedelta(days=31))['reminded'] == [card_id]
    assert run_at(app, [finding()], now + timedelta(days=40))['reminded'] == []
    assert run_at(app, [finding()], now + timedelta(days=62))['reminded'] == [card_id]
    body = comments(client, admin, card_id)[0]
    assert body.startswith('Reminder: this has been open for 31 days')
    # Reminders are comments on the owner's card, so they ring the bell.
    assert any(i['kind'] == 'comment' for i in bell(client, admin)['items'])
    assert run_at(app, [finding()], now + timedelta(days=200), remind_after_days=None)['reminded'] == []


def test_review_and_dismiss(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    reviewed = client.post(f'/api/automation/cards/{card_id}/review', headers=bearer(admin))
    assert reviewed.status_code == 200 and reviewed.json['automation_reviewed_at']
    dismissed = client.post(f'/api/automation/cards/{card_id}/dismiss', headers=bearer(admin))
    assert dismissed.json['status'] == 'done' and dismissed.json['automation_dismissed_at']
    result = report(client, ai, [finding()])
    assert result['suppressed'] == [card_id] and result['reopened'] == []
    client.post(f'/api/automation/cards/{card_id}/dismiss', json={'dismissed': False}, headers=bearer(admin))
    assert report(client, ai, [finding()])['reopened'] == [card_id]


def test_trashed_card_is_suppressed(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    assert client.delete(f'/api/cards/{card_id}', headers=bearer(admin)).status_code == 204
    assert report(client, ai, [finding()])['suppressed'] == [card_id]


def test_review_unknown_card_is_404(ctx):
    client, admin, _ai = ctx
    plain = client.post('/api/cards', json={'title': 'hand made'}, headers=bearer(admin)).json
    assert client.post(f'/api/automation/cards/{plain["id"]}/review', headers=bearer(admin)).status_code == 404


@pytest.mark.parametrize('body, message', [
    ({'findings': []}, 'source'),
    ({'source': 'x'}, 'findings'),
    ({'source': 'x', 'findings': [{'fingerprint': 'a', 'title': 't', 'severity': 'urgent'}]}, 'severity'),
    ({'source': 'x', 'findings': [{'title': 't', 'severity': 'low'}]}, 'fingerprint'),
    ({'source': 'x', 'findings': [finding('a'), finding('a')]}, 'twice'),
    ({'source': 'x', 'findings': [], 'owner': 'nobody'}, 'owner'),
    ({'source': 'x', 'findings': [], 'category': 'Nope'}, 'category'),
    ({'source': 'x', 'findings': [], 'remind_after_days': 0}, 'remind_after_days'),
])
def test_bad_reports_are_rejected_whole(ctx, body, message):
    client, admin, ai = ctx
    response = client.post('/api/automation/report', json=body, headers=bearer(ai))
    assert response.status_code == 400 and message in response.json['error']
    assert client.get('/api/cards', headers=bearer(admin)).json == []


def test_browser_needs_csrf(app, ctx):
    client = app.test_client()
    response = client.post('/api/automation/report', json={'source': 'x', 'findings': []})
    assert response.status_code in (401, 403)


def test_report_is_logged(app, ctx):
    client, _admin, ai = ctx
    report(client, ai, [finding()])
    log = (app.config['ACTIVITY_LOG_PATH']).read_text().splitlines()
    entries = [json.loads(line) for line in log]
    actions = [e['action'] for e in entries]
    assert 'card.create' in actions
    summary = next(e for e in entries if e['action'] == 'automation.report')
    assert summary['user'] == 'local-ai' and summary['findings'] == 1 and len(summary['created']) == 1


def test_old_database_gets_the_table(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    path = tmp_path / 'old.db'
    create_app(path)
    conn = database.connect(path)
    conn.execute('DROP TABLE automation_findings')
    conn.commit()
    conn.close()
    create_app(path)
    conn = database.connect(path)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'automation_findings'").fetchone()
    conn.close()


def test_cards_default_to_a_security_category(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    assert card(client, admin, card_id)['category'] == 'Security'
    cats = client.get('/api/categories', headers=bearer(admin)).json
    assert [(c['name'], c['color']) for c in cats] == [('Security', 'red')]
    # Created once, reused afterwards.
    report(client, ai, [finding(), finding('nas:smart:sda')])
    assert len(client.get('/api/categories', headers=bearer(admin)).json) == 1


def test_existing_security_category_is_reused_case_insensitively(ctx):
    client, admin, ai = ctx
    client.post('/api/categories', json={'name': 'security', 'color': 'blue'}, headers=bearer(admin))
    card_id = report(client, ai, [finding()])['created'][0]
    assert card(client, admin, card_id)['category'] == 'security'


def test_uncategorized_cards_are_backfilled_but_chosen_ones_kept(app, ctx):
    client, admin, ai = ctx
    ids = report(client, ai, [finding('a:x'), finding('b:x')])['created']
    client.post('/api/categories', json={'name': 'HomeLab'}, headers=bearer(admin))
    conn = database.connect(app.config['DATABASE_PATH'])
    conn.execute('UPDATE cards SET category = NULL WHERE id = ?', (ids[0],))   # an older card
    conn.commit()
    conn.close()
    client.put(f'/api/cards/{ids[1]}', json={'category': 'HomeLab'}, headers=bearer(admin))
    report(client, ai, [finding('a:x'), finding('b:x')])
    assert card(client, admin, ids[0])['category'] == 'Security'
    assert card(client, admin, ids[1])['category'] == 'HomeLab'
    assert comments(client, admin, ids[0]) == []


def test_report_category_overrides_the_default(ctx):
    client, admin, ai = ctx
    client.post('/api/categories', json={'name': 'HomeLab'}, headers=bearer(admin))
    card_id = report(client, ai, [finding()], category='HomeLab')['created'][0]
    assert card(client, admin, card_id)['category'] == 'HomeLab'


# --- One transaction per report -------------------------------------------------

def board_rows(app):
    """(cards, findings, notifications) in the database."""
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        return tuple(conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                     for table in ('cards', 'automation_findings', 'notifications'))
    finally:
        conn.close()


def test_simultaneous_reports_create_one_card_per_finding(app, ctx):
    _, _, key = ctx
    rounds, per_report = 5, 10
    for number in range(rounds):
        findings = [finding(f'round{number}:{n}') for n in range(per_report)]
        barrier, responses = threading.Barrier(2), []

        def send():
            client = app.test_client(use_cookies=False)
            barrier.wait(timeout=30)
            responses.append(client.post('/api/automation/report', headers=bearer(key), json={
                'source': 'ansible', 'owner': 'admin', 'complete': False, 'findings': findings}))

        threads = [threading.Thread(target=send) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)

        assert [r.status_code for r in responses] == [200, 200]
        # One report created every card; the other found them all there.
        assert sorted(len(r.json['created']) for r in responses) == [0, per_report]
        assert sorted(len(r.json['unchanged']) for r in responses) == [0, per_report]
        assert board_rows(app)[:2] == ((number + 1) * per_report,) * 2


def test_report_that_fails_midway_changes_nothing(app, ctx, monkeypatch):
    client, _, key = ctx
    existing = report(client, key, [finding('old', severity='low')])['created'][0]
    before = board_rows(app)
    notify, calls = automation.comment_repo.notify, []

    def failing_notify(*args, **kwargs):
        calls.append(args)
        if len(calls) == 2:
            raise RuntimeError('stopped')
        return notify(*args, **kwargs)

    # "old" changes and gets a comment, "a" is created, then "b" fails.
    findings = [finding('old', severity='critical'), finding('a'), finding('b')]
    app.config['PROPAGATE_EXCEPTIONS'] = False
    with monkeypatch.context() as patch:
        patch.setattr(automation.comment_repo, 'notify', failing_notify)
        response = client.post('/api/automation/report', headers=bearer(key),
                               json={'source': 'ansible', 'owner': 'admin', 'findings': findings})
    assert response.status_code == 500 and len(calls) == 2
    assert board_rows(app) == before
    assert card(client, key, existing)['priority'] == 'low'
    assert comments(client, key, existing) == []

    # Sending it again applies all of it, with no duplicates.
    result = report(client, key, findings)
    assert len(result['created']) == 2 and result['updated'] == [existing]
    assert board_rows(app)[:2] == (3, 3)


def test_report_commits_once(app, ctx):
    client, _, key = ctx
    report(client, key, [finding('changed', severity='low'), finding('missing')])
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        actor = conn.execute("SELECT id FROM users WHERE username = 'local-ai'").fetchone()['id']
        clean = automation.validate_report(conn, {'source': 'ansible', 'owner': 'admin', 'findings': [
            finding('changed'), finding('new-1'), finding('new-2')]})
        statements = []
        conn.set_trace_callback(statements.append)
        result = automation.apply_report(conn, clean, actor)
    finally:
        conn.close()
    assert result['created'] and result['updated'] and result['missing']
    assert [s for s in statements if s.startswith('COMMIT')] == ['COMMIT']
