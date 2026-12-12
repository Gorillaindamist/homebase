"""Automated findings: one card per issue across repeated scans, the review inbox,
reminders, reopen and dismiss."""
import threading
from datetime import datetime, timedelta, timezone

import pytest

from helpers import activity_log, add_user, admin_session, bearer
from homebase import database
from homebase.features import automation


@pytest.fixture
def ctx(app):
    """client, admin key (the human), and the local AI's key (a regular user)."""
    admin = admin_session(app)
    return app.test_client(use_cookies=False), admin, add_user(app, admin, 'local-ai')['key']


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


def test_a_large_report_fits_but_other_requests_keep_the_small_limit(ctx):
    client, admin, ai = ctx
    big = [finding(f'host:{i}', description='x' * 2000) for i in range(50)]   # about 100 KB
    assert len(report(client, ai, big)['created']) == 50
    response = client.post('/api/cards', json={'title': 't', 'description': 'x' * 70_000}, headers=bearer(ai))
    assert response.status_code == 413


def test_new_finding_creates_one_card_waiting_for_review(ctx):
    client, admin, ai = ctx
    result = report(client, ai, [finding()])
    assert len(result['created']) == 1
    c = card(client, admin, result['created'][0])
    assert c['priority'] == 'high' and c['status'] == 'todo'
    # The AI owns it until someone accepts it.
    assert c['owner_name'] == 'local-ai' and c['creator_name'] == 'local-ai'
    assert c['automation_source'] == 'ansible' and c['automation_severity'] == 'critical'
    assert c['automation_reviewed_at'] is None
    # Critical findings get a short default due date.
    assert c['due_date'] == (datetime.now(timezone.utc).date() + timedelta(days=3)).isoformat()
    # The report's owner hears about it on the bell.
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
    # The kept previous state comes first, then the severity note.
    assert comments(client, admin, card_id)[0].startswith('Previous state before the')
    assert any('severity critical → medium' in b for b in comments(client, admin, card_id))


def test_title_and_description_changes_keep_the_previous_state(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    result = report(client, ai, [finding(title='pve2: /var 95% full', description='Scanned 06:00, 95%')])
    assert result['updated'] == [card_id] and result['unchanged'] == []
    c = card(client, admin, card_id)
    assert c['title'] == 'pve2: /var 95% full' and c['description'] == 'Scanned 06:00, 95%'
    # The old title and description are kept in a comment before the overwrite.
    history = comments(client, admin, card_id)[0]
    assert history.startswith('Previous state before the')
    assert 'Title: pve2:disk:/var problem' in history
    assert 'disk at 94%' in history
    # The AI still owns the card, so the update doesn't ring anyone.
    assert [i['kind'] for i in bell(client, admin)['items']] == ['automation']
    # A third scan with the same details adds nothing.
    assert report(client, ai, [finding(title='pve2: /var 95% full', description='Scanned 06:00, 95%')])['unchanged'] == [card_id]
    assert len(comments(client, admin, card_id)) == 1


def test_long_previous_description_is_truncated_to_fit(ctx):
    client, admin, ai = ctx
    long_desc = 'x' * 5000
    card_id = report(client, ai, [finding(description=long_desc)])['created'][0]
    assert report(client, ai, [finding(description='checked again')])['updated'] == [card_id]
    history = comments(client, admin, card_id)[0]
    assert '… (truncated)' in history
    assert len(history) <= 2000
    assert history.count('x') < 5000


def test_accepting_hands_the_card_over_and_later_updates_ring(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    accepted = client.post(f'/api/automation/cards/{card_id}/review', headers=bearer(admin))
    assert accepted.json['owner_name'] == 'admin'
    report(client, ai, [finding(description='disk at 97%')])
    kinds = [i['kind'] for i in bell(client, admin)['items']]
    assert kinds.count('comment') == 1 and kinds.count('automation') == 1


def test_accepting_keeps_an_owner_someone_already_chose(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    # Someone unassigns it by hand before accepting: that choice stands.
    client.put(f'/api/cards/{card_id}', json={'owner': None}, headers=bearer(admin))
    client.post(f'/api/automation/cards/{card_id}/review', headers=bearer(admin))
    assert card(client, admin, card_id)['owner_id'] is None


def test_unaccepted_card_that_reopens_tells_the_report_owner(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    client.put(f'/api/cards/{card_id}', json={'status': 'done'}, headers=bearer(admin))
    assert report(client, ai, [finding()])['reopened'] == [card_id]
    assert any(i['kind'] == 'automation' and i['detail'] == 'reopened'
               for i in bell(client, admin)['items'])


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


def test_reopened_card_keeps_its_old_state_in_a_comment(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    client.post(f'/api/automation/cards/{card_id}/review', headers=bearer(admin))
    client.put(f'/api/cards/{card_id}', json={'status': 'done'}, headers=bearer(admin))
    result = report(client, ai, [finding(title='pve2: /var 99% full', description='worse now')])
    assert result['reopened'] == [card_id]
    bodies = comments(client, admin, card_id)
    assert any(b.startswith('Previous state before the') and 'Title: pve2:disk:/var problem' in b
               for b in bodies)
    assert 'Detected again' in bodies[-1]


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
    # Nobody has accepted the card yet, so the report's owner is told directly.
    assert any(i['kind'] == 'automation' and i['detail'] == 'still-open'
               for i in bell(client, admin)['items'])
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


def test_report_is_logged(app, ctx):
    client, _admin, ai = ctx
    report(client, ai, [finding()])
    entries = activity_log(app)
    actions = [e['action'] for e in entries]
    assert 'card.create' in actions
    summary = next(e for e in entries if e['action'] == 'automation.report')
    assert summary['user'] == 'local-ai' and summary['findings'] == 1 and len(summary['created']) == 1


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


# ------------------------------------------- frequent checks: closing and silence

def run_silent(app, since, now):
    conn = database.connect(app.config['DATABASE_PATH'])
    try:
        return automation.flag_silent(conn, since, now)
    finally:
        conn.close()


def scans(client, key):
    return [c for c in client.get('/api/cards', headers=bearer(key)).json if c['automation_source']]


def test_close_fixed_finishes_the_card_tells_its_owner_and_rings_again_if_it_returns(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    client.post(f'/api/automation/cards/{card_id}/review', headers=bearer(admin))
    assert report(client, ai, [], close_fixed=True)['closed'] == [card_id]
    c = card(client, admin, card_id)
    assert c['status'] == 'done' and c['owner_name'] == 'local-ai'
    assert comments(client, admin, card_id)[-1].startswith('Fixed:')
    assert bell(client, admin)['items'][0]['detail'] == 'fixed'
    assert report(client, ai, [], close_fixed=True)['closed'] == []   # said once

    assert report(client, ai, [finding()], close_fixed=True)['reopened'] == [card_id]
    item = bell(client, admin)['items'][0]
    assert (item['kind'], item['detail']) == ('automation', 'reopened')


def test_close_fixed_clears_an_unreviewed_card_out_of_the_inbox(ctx):
    client, admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    report(client, ai, [])   # already marked missing by an older kind of report
    assert report(client, ai, [], close_fixed=True)['closed'] == [card_id]
    c = card(client, admin, card_id)
    assert c['automation_reviewed_at'] and c['automation_missing_since'] is None


def test_close_fixed_leaves_partial_and_dismissed_alone(ctx):
    client, _admin, ai = ctx
    card_id = report(client, ai, [finding()])['created'][0]
    assert report(client, ai, [], close_fixed=True, complete=False)['closed'] == []
    client.post(f'/api/automation/cards/{card_id}/dismiss', json={}, headers=bearer(ai))
    assert report(client, ai, [], close_fixed=True)['closed'] == []


def test_a_source_that_goes_quiet_gets_one_card_until_it_reports(app, ctx):
    client, admin, ai = ctx
    start = datetime.now(timezone.utc)
    report(client, ai, [], expect_within=15)
    assert run_silent(app, start, start + timedelta(minutes=14)) == 0
    assert run_silent(app, start, start + timedelta(minutes=17)) == 1
    assert run_silent(app, start, start + timedelta(minutes=30)) == 0   # once
    [c] = scans(client, admin)
    assert c['title'] == '[ansible] has stopped reporting'
    assert bell(client, admin)['items'][0]['kind'] == 'automation'
    # Even a partial report proves it's back.
    assert report(client, ai, [], complete=False, expect_within=15)['closed'] == [c['id']]
    # Quiet again: the same card comes back.
    assert run_silent(app, start, start + timedelta(hours=1)) == 1
    assert [(x['id'], x['status']) for x in scans(client, admin)] == [(c['id'], 'todo')]


def test_silence_is_counted_from_homebases_start_and_only_when_promised(app, ctx):
    client, _admin, ai = ctx
    now = datetime.now(timezone.utc) + timedelta(days=1)
    report(client, ai, [], expect_within=15)
    # Homebase was off all day and has just started: nobody could report.
    assert run_silent(app, now - timedelta(minutes=5), now) == 0
    report(client, ai, [])   # a report without expect_within ends the promise
    assert run_silent(app, now - timedelta(days=1), now) == 0


def test_frequent_reports_with_nothing_new_stay_out_of_the_activity_log(app, ctx):
    client, _admin, ai = ctx
    for _ in range(3):
        report(client, ai, [finding()], expect_within=15)
    assert [e['action'] for e in activity_log(app)].count('automation.report') == 1


@pytest.mark.parametrize('extra', [{'close_fixed': 'yes'}, {'expect_within': 0}, {'expect_within': True},
                                   {'expect_within': '15'}, {'expect_within': 10**9}])
def test_bad_frequent_check_fields_are_refused(ctx, extra):
    client, _admin, ai = ctx
    body = {'source': 'x', 'findings': [], **extra}
    assert client.post('/api/automation/report', json=body, headers=bearer(ai)).status_code == 400


# ------------------------------------------- the Systems page

def systems(client, admin):
    response = client.get('/api/systems', headers=bearer(admin))
    assert response.status_code == 200, response.json
    return [(s['system'], s['state'], [f['title'] for f in s['findings']]) for s in response.json]


def pihole(client, ai, findings=(), source='pihole-dns', **extra):
    return report(client, ai, list(findings), source=source, system='Pi-hole', close_fixed=True, **extra)


def test_a_healthy_system_shows_with_the_facts_of_its_latest_report(ctx):
    client, admin, ai = ctx
    report(client, ai, [])   # no system: not listed
    pihole(client, ai, facts=[['Blocking', 'Off']])
    pihole(client, ai, facts=[['Blocking', 'On'], ['Version', 'v6.6']])
    [system] = client.get('/api/systems', headers=bearer(admin)).json
    assert (system['system'], system['state'], system['findings']) == ('Pi-hole', 'ok', [])
    assert [(c['source'], c['facts']) for c in system['checks']] == [
        ('pihole-dns', [['Blocking', 'On'], ['Version', 'v6.6']])]
    report(client, ai, [], source='pihole-dns')
    assert systems(client, admin) == []   # a report without it takes it off


def test_the_same_tool_at_two_addresses_is_two_systems(ctx):
    client, admin, ai = ctx
    pihole(client, ai, address='10.0.0.3', source='b')
    pihole(client, ai, [finding('dns')], address='10.0.0.2', source='a')
    listed = client.get('/api/systems', headers=bearer(admin)).json
    assert [(s['system'], s['address'], s['state']) for s in listed] == [
        ('Pi-hole', '10.0.0.2', 'critical'), ('Pi-hole', '10.0.0.3', 'ok')]


def test_a_system_is_as_bad_as_its_worst_open_finding(ctx):
    client, admin, ai = ctx
    pihole(client, ai)
    [medium] = pihole(client, ai, [finding('lists', 'medium')], source='pihole')['created']
    assert systems(client, admin) == [('Pi-hole', 'warning', ['lists problem'])]
    pihole(client, ai, [finding('dns')])
    assert systems(client, admin) == [('Pi-hole', 'critical', ['dns problem', 'lists problem'])]
    pihole(client, ai)   # fixed
    client.post(f'/api/automation/cards/{medium}/review', headers=bearer(admin))
    assert systems(client, admin) == [('Pi-hole', 'warning', ['lists problem'])]   # accepted is still open
    client.post(f'/api/automation/cards/{medium}/dismiss', json={}, headers=bearer(admin))
    assert systems(client, admin) == [('Pi-hole', 'ok', [])]


def test_a_dismissed_critical_problem_still_shows_until_it_is_gone(ctx):
    client, admin, ai = ctx
    [card_id] = pihole(client, ai, [finding('dns')])['created']
    client.post(f'/api/automation/cards/{card_id}/dismiss', json={}, headers=bearer(admin))
    pihole(client, ai, [finding('dns')])
    assert systems(client, admin) == [('Pi-hole', 'critical', ['dns problem'])]
    # A moment later: in the same second, the finding would look just as fresh.
    conn = database.connect(client.application.config['DATABASE_PATH'])
    conn.execute("UPDATE automation_findings SET last_seen = '2020-01-01T00:00:00Z'")
    conn.commit()
    conn.close()
    pihole(client, ai)
    assert systems(client, admin) == [('Pi-hole', 'ok', [])]


def test_a_silent_system_is_not_healthy_and_dismissing_that_retires_it(app, ctx):
    client, admin, ai = ctx
    now = datetime.now(timezone.utc)
    pihole(client, ai, expect_within=15)
    run_silent(app, now, now + timedelta(hours=1))
    silent = [('Pi-hole', 'silent', ['[pihole-dns] has stopped reporting'])]
    assert systems(client, admin) == silent
    card_id = scans(client, admin)[0]['id']
    client.post(f'/api/automation/cards/{card_id}/dismiss', json={}, headers=bearer(admin))
    assert systems(client, admin) == []
    pihole(client, ai, expect_within=15)   # it reports again after all
    assert systems(client, admin) == [('Pi-hole', 'ok', [])]


def test_status_reports_with_nothing_new_stay_out_of_the_activity_log(app, ctx):
    client, _admin, ai = ctx
    pihole(client, ai)
    assert [e['action'] for e in activity_log(app)].count('automation.report') == 0


@pytest.mark.parametrize('extra', [
    {'system': ''}, {'system': 5}, {'system': 'x' * 51}, {'facts': [['a', 'b']]}, {'address': '10.0.0.2'},
    {'system': 'x', 'address': 5}, {'system': 'x', 'facts': {'a': 'b'}},
    {'system': 'x', 'facts': ['ab']}, {'system': 'x', 'facts': [['a', 5]]}, {'system': 'x', 'facts': [['a', 'b']] * 31}])
def test_bad_system_fields_are_refused(ctx, extra):
    client, admin, ai = ctx
    body = {'source': 'x', 'findings': [], **extra}
    assert client.post('/api/automation/report', json=body, headers=bearer(ai)).status_code == 400
    assert systems(client, admin) == []
