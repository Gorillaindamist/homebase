"""Phone notifications: queueing, delivery, retries, the background worker and its lock, the VAPID key."""

import os
import stat
import subprocess
import sys
import textwrap
import threading
import time
from datetime import datetime, timezone

import pytest

from homebase import config, database
from homebase.app import create_app
from homebase.features import push, push_endpoints, push_keys
from homebase.features import reminders as reminder_repo
from homebase.system import scheduler
from push_helpers import (Phone, ago, browser, card_for, conn, people, push_on, tick)  # noqa: F401 (fixtures)

R = push_endpoints.SendResult


def subscribe(client, phone, **extra):
    response = client.post('/api/push/subscribe', json=phone.subscription(**extra))
    assert response.status_code == 201, response.json
    return response.json


def comment(people, card, body='Is this done?', who='bob'):
    response = people[who].post(f"/api/cards/{card['id']}/comments", json={'body': body})
    assert response.status_code == 201, response.json


def deliveries(conn):
    return conn.execute('SELECT * FROM push_deliveries ORDER BY id').fetchall()


def parse(stamp):
    return datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- delivery

def test_a_comment_reaches_the_phone_with_a_link_and_tag(app, people, push_on, conn):
    phone = Phone('alice')
    subscribe(people['alice'], phone)
    card = card_for(people['alice'], title='Fix the fence')
    comment(people, card, 'Picked up the boards')
    assert tick(conn, app)['sent'] == 1
    [message] = push_on.to(phone)
    assert message['title'] == ''   # the phone shows the app's name itself
    assert message['body'].startswith('bob ') and '“Fix the fence”' in message['body']
    assert 'Picked up the boards' in message['body']
    assert message['tag'] == f"card-{card['id']}"
    notification_id = conn.execute('SELECT id FROM notifications ORDER BY id DESC').fetchone()['id']
    assert message['url'] == f'/?notification={notification_id}'
    assert message['badge'] == 1
    _, _, headers = push_on.sent[0]
    assert headers['Authorization'].startswith('vapid t=') and headers['Content-Encoding'] == 'aes128gcm'
    assert 0 < int(headers['TTL']) <= config.PUSH_TTL and headers['Urgency'] == 'normal'
    # Sent once only.
    assert tick(conn, app)['sent'] == 0 and len(push_on.sent) == 1


def test_hidden_content(app, people, push_on, conn):
    phone = Phone('alice')
    subscribe(people['alice'], phone, hide_content=True)
    comment(people, card_for(people['alice'], title='Secret surprise party'))
    tick(conn, app)
    [message] = push_on.to(phone)
    assert message['body'] == push.HIDDEN_BODY and 'Secret' not in str(message)


def test_every_send_uses_fresh_claims(app, people, push_on, conn, monkeypatch):
    seen = []
    real = push._claims

    def claims(endpoint):
        made = real(endpoint)
        seen.append(made)
        return made
    monkeypatch.setattr(push, '_claims', claims)
    phones = [Phone('one'), Phone('two')]
    for phone in phones:
        subscribe(browser(app, 'alice'), phone)
    comment(people, card_for(people['alice']))
    tick(conn, app)
    assert len(seen) == 2 and seen[0] is not seen[1]
    assert seen[0]['aud'] == 'https://web.push.apple.com' and seen[0]['sub'] == config.PUSH_CONTACT


def test_no_transaction_is_open_while_sending(app, people, push_on, conn):
    push_on.watch_conn = conn
    subscribe(people['alice'], Phone('alice'))
    subscribe(browser(app, 'alice'), Phone('two'))
    comment(people, card_for(people['alice']))
    assert tick(conn, app)['sent'] == 2


def test_partial_failure_retries_only_the_failed_device(app, people, push_on, conn):
    good, bad = Phone('good'), Phone('bad')
    subscribe(people['alice'], good)
    subscribe(browser(app, 'alice'), bad)
    push_on.answers[bad.endpoint] = [R(500, error='oops'), R(201)]
    comment(people, card_for(people['alice']))
    result = tick(conn, app)
    assert (result['sent'], result['pending']) == (1, 1)
    retry = conn.execute("SELECT * FROM push_deliveries WHERE status = 'pending'").fetchone()
    assert retry['attempts'] == 1 and retry['last_http_status'] == 500
    with database.transaction(conn):
        conn.execute("UPDATE push_deliveries SET next_attempt_at = ? WHERE status = 'pending'", (ago(seconds=1),))
    assert tick(conn, app)['sent'] == 1
    assert len(push_on.to(good)) == 1 and len(push_on.to(bad)) == 2
    assert {row['status'] for row in deliveries(conn)} == {'sent'}


@pytest.mark.parametrize('answer, at_least, at_most', [
    (R(429, retry_after=120), 119, 125),          # Retry-After wins over a shorter backoff
    (R(503), 23, 37),                             # 30 s ± 20%
    (R(None, error='connect: ConnectTimeoutError'), 23, 37),
])
def test_temporary_failures_back_off(app, people, push_on, conn, answer, at_least, at_most):
    phone = Phone('alice')
    subscribe(people['alice'], phone)
    push_on.answers[phone.endpoint] = [answer]
    comment(people, card_for(people['alice']))
    before = datetime.now(timezone.utc)
    tick(conn, app)
    [row] = deliveries(conn)
    assert row['status'] == 'pending' and row['attempts'] == 1
    wait = (parse(row['next_attempt_at']) - before).total_seconds()
    assert at_least <= wait <= at_most


def test_backoff_grows_and_is_capped():
    assert 24 <= push.backoff(1, None) <= 36
    assert 48 <= push.backoff(2, None) <= 72
    assert push.backoff(20, None) <= push.BACKOFF_CAP
    assert push.backoff(1, 7200) == 7200


def test_gives_up_after_max_attempts(app, people, push_on, conn):
    phone = Phone('alice')
    subscribe(people['alice'], phone)
    push_on.answers[phone.endpoint] = [R(503)]
    comment(people, card_for(people['alice']))
    for attempt in range(1, push.MAX_ATTEMPTS + 1):
        tick(conn, app)
        [row] = deliveries(conn)
        assert row['attempts'] == attempt
        with database.transaction(conn):
            conn.execute('UPDATE push_deliveries SET next_attempt_at = ?', (ago(seconds=1),))
    assert row['status'] == 'failed'
    assert len(push_on.sent) == push.MAX_ATTEMPTS
    assert conn.execute('SELECT last_failure_at FROM push_subscriptions').fetchone()[0]


@pytest.mark.parametrize('status', [400, 403, 413])
def test_permanent_errors_fail_at_once(app, people, push_on, conn, status):
    phone = Phone('alice')
    subscribe(people['alice'], phone)
    push_on.answers[phone.endpoint] = [R(status, error='BadJwtToken')]
    comment(people, card_for(people['alice']))
    tick(conn, app)
    [row] = deliveries(conn)
    assert row['status'] == 'failed' and row['attempts'] == 1 and row['last_http_status'] == status


@pytest.mark.parametrize('status', [404, 410])
def test_a_gone_subscription_is_removed(app, people, push_on, conn, status):
    phone, other = Phone('alice'), Phone('other')
    subscribe(people['alice'], phone)
    subscribe(browser(app, 'alice'), other)
    push_on.answers[phone.endpoint] = [R(status)]
    comment(people, card_for(people['alice']))
    result = tick(conn, app)
    assert result['gone'] == 1 and result['sent'] == 1
    assert [row['endpoint'] for row in conn.execute('SELECT endpoint FROM push_subscriptions')] == [other.endpoint]


def test_a_device_that_moves_mid_batch_gets_nothing_of_the_previous_owners(app, people, push_on, conn,
                                                                          monkeypatch):
    phone = Phone('shared')
    subscribe(people['alice'], phone)
    comment(people, card_for(people['alice'], title='Secret surprise party'))
    real = push.claim

    def claim_then_bob_signs_in(connection):
        jobs = real(connection)
        subscribe(people['bob'], phone)   # bob takes the browser after the worker claimed alice's alert
        return jobs
    monkeypatch.setattr(push, 'claim', claim_then_bob_signs_in)
    tick(conn, app)
    assert push_on.sent == []
    [device] = conn.execute('SELECT user_id, last_success_at FROM push_subscriptions').fetchall()
    assert device['user_id'] == people['ids']['bob'] and device['last_success_at'] is None


def test_nothing_is_sent_after_the_ttl(app, people, push_on, conn):
    phone = Phone('alice')
    subscribe(people['alice'], phone)
    push_on.answers[phone.endpoint] = [R(503)]
    comment(people, card_for(people['alice']))
    tick(conn, app)
    with database.transaction(conn):
        conn.execute('UPDATE notifications SET created_at = ?', (ago(seconds=config.PUSH_TTL + 5),))
        conn.execute('UPDATE push_deliveries SET next_attempt_at = ?', (ago(seconds=1),))
    tick(conn, app)
    assert deliveries(conn)[0]['status'] == 'expired' and len(push_on.sent) == 1


def test_sending_rows_left_by_a_dead_worker_are_recovered(app, people, push_on, conn):
    subscribe(people['alice'], Phone('alice'))
    comment(people, card_for(people['alice']))
    push.queue(conn)
    assert len(push.claim(conn)) == 1          # claimed, then the worker died
    assert push.claim(conn) == []
    with database.transaction(conn):
        conn.execute('UPDATE push_deliveries SET updated_at = ?', (ago(minutes=6),))
    assert tick(conn, app)['sent'] == 1


def test_finished_history_is_pruned(app, people, push_on, conn):
    subscribe(people['alice'], Phone('alice'))
    comment(people, card_for(people['alice']))
    tick(conn, app)
    with database.transaction(conn):
        conn.execute('UPDATE push_deliveries SET updated_at = ?', (ago(days=8),))
    push.housekeeping(conn)
    assert deliveries(conn) == []


def test_a_trashed_cards_notifications_are_not_sent(app, people, push_on, conn):
    subscribe(people['bob'], Phone('bob'))
    card = card_for(people['bob'])
    comment(people, card, who='alice')
    people['bob'].delete(f"/api/cards/{card['id']}")
    tick(conn, app)
    assert push_on.sent == []


# ----------------------------------------------------- what gets queued at all

def test_notifications_from_before_a_device_are_never_sent_to_it(app, people, push_on, conn):
    comment(people, card_for(people['alice']))
    with database.transaction(conn):
        conn.execute('UPDATE notifications SET created_at = ?', (ago(minutes=5),))
    subscribe(people['alice'], Phone('alice'))
    assert push.queue(conn) == 0
    assert conn.execute('SELECT COUNT(*) FROM notifications WHERE push_queued_at IS NULL').fetchone()[0] == 0


def test_upgrading_never_queues_old_notifications(app, people, push_on, conn, tmp_path):
    subscribe(people['alice'], Phone('alice'))
    comment(people, card_for(people['alice']))
    # As an older Homebase left it: the notification exists, the column doesn't.
    with database.transaction(conn):
        conn.execute('DROP INDEX idx_notifications_push_queue')
        conn.execute('ALTER TABLE notifications DROP COLUMN push_queued_at')
        conn.execute("UPDATE push_subscriptions SET created_at = '2000-01-01T00:00:00Z'")
    database.initialize(app.config['DATABASE_PATH'])
    assert conn.execute('SELECT COUNT(*) FROM notifications WHERE push_queued_at IS NULL').fetchone()[0] == 0
    assert push.queue(conn) == 0
    assert tick(conn, app)['sent'] == 0 and push_on.sent == []


def test_while_off_notifications_are_marked_and_nothing_is_sent(app, people, push_on, conn, monkeypatch):
    subscribe(people['alice'], Phone('alice'))
    monkeypatch.setattr(config, 'PUSH_CONTACT', '')
    comment(people, card_for(people['alice']))
    assert push.queue(conn) == 0
    assert tick(conn, app) == {'sent': 0, 'pending': 0, 'failed': 0, 'gone': 0}
    monkeypatch.setattr(config, 'PUSH_CONTACT', 'mailto:admin@homebase-tests.org')
    assert tick(conn, app)['sent'] == 0   # turning it back on doesn't send the backlog


# ------------------------------------------------------------- the worker

def test_a_tick_makes_due_reminders_and_sends_them_once(app, people, push_on, monkeypatch):
    today = datetime.now(timezone.utc).date().isoformat()
    monkeypatch.setattr(reminder_repo, 'today_local', lambda: today)
    phone = Phone('alice')
    subscribe(people['alice'], phone)
    created = people['alice'].post('/api/reminders', json={'title': 'Call the plumber', 'remind_on': today})
    assert created.status_code == 201, created.json
    worker = scheduler.Scheduler(app.config['DATABASE_PATH'])
    try:
        first = worker.tick()
        assert first['due'] == 1 and first['sent'] == 1
        assert worker.tick()['sent'] == 0
    finally:
        worker.release()
    [message] = push_on.to(phone)
    assert message['body'] == 'Reminder: Call the plumber'
    assert message['tag'] == f"reminder-{created.json['id']}"
    assert push_on.sent[0][2]['Urgency'] == 'high'
    # The bell shows it once, without a poll having made it.
    bell = people['alice'].get('/api/notifications').json
    assert [item['kind'] for item in bell['items']].count('reminder') == 1


def test_create_app_never_starts_the_worker(app):
    assert not any(t.name == 'homebase-scheduler' for t in threading.enumerate())
    assert scheduler._started is None


def test_it_can_be_turned_off(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    monkeypatch.setattr(config, 'SCHEDULER', False)
    create_app(tmp_path / 'test.db', scheduler=True)
    assert scheduler._started is None


def test_scheduler_true_starts_one_thread(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    monkeypatch.setattr(scheduler, '_started', None)
    try:
        create_app(tmp_path / 'test.db', scheduler=True)
        create_app(tmp_path / 'test.db', scheduler=True)
        threads = [t for t in threading.enumerate() if t.name == 'homebase-scheduler']
        assert len(threads) == 1
    finally:
        if scheduler._started:
            scheduler._started.stop()
    assert not any(t.name == 'homebase-scheduler' and t.is_alive() for t in threading.enumerate())


HOLDER = textwrap.dedent('''
    import fcntl, sys, time
    handle = open(sys.argv[1], "a+")
    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
    print("locked", flush=True)
    time.sleep(60)
''')


def test_only_one_process_works_and_another_takes_over_when_it_dies(tmp_path):
    push_dir = tmp_path / 'push'
    push_dir.mkdir()
    holder = subprocess.Popen([sys.executable, '-c', HOLDER, str(push_dir / scheduler.LOCK_NAME)],
                              stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == 'locked'
        waiting = scheduler.Scheduler(tmp_path / 'test.db', push_dir=push_dir)
        assert waiting.try_lock() is False
        holder.kill()           # the active worker dies without cleaning up
        holder.wait(10)
        deadline = time.monotonic() + 5
        while not waiting.try_lock():
            assert time.monotonic() < deadline, 'the lock was never released'
            time.sleep(0.05)
        third = scheduler.Scheduler(tmp_path / 'test.db', push_dir=push_dir)
        assert third.try_lock() is False   # and now this one holds it
        waiting.release()
        assert third.try_lock() is True
        third.release()
    finally:
        holder.kill()
        holder.stdout.close()


def test_a_tick_survives_a_failing_step(app, people, push_on, monkeypatch):
    subscribe(people['alice'], Phone('alice'))
    comment(people, card_for(people['alice']))

    def broken(*_args):
        raise database.sqlite3.OperationalError('database is locked')
    monkeypatch.setattr(reminder_repo, 'due_notices', broken)
    worker = scheduler.Scheduler(app.config['DATABASE_PATH'])
    try:
        assert worker.tick()['sent'] == 1
    finally:
        worker.release()


# ------------------------------------------------------------- the VAPID key

MAKE_KEY = textwrap.dedent('''
    import sys
    from pathlib import Path
    from homebase.features import push_keys
    print(push_keys.public_key(Path(sys.argv[1])))
''')


def test_the_key_is_made_once_even_by_racing_processes(tmp_path):
    push_dir = tmp_path / 'push'
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env = {**os.environ, 'PYTHONPATH': root, 'SECRET_KEY': 'x' * 40}
    procs = [subprocess.Popen([sys.executable, '-c', MAKE_KEY, str(push_dir)], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, env=env) for _ in range(6)]
    keys = set()
    for proc in procs:
        out, err = proc.communicate(timeout=60)
        assert proc.returncode == 0, err
        keys.add(out.strip())
    assert len(keys) == 1
    files = sorted(p.name for p in push_dir.iterdir())
    assert files == [push_keys.KEY_NAME]   # no temporary files left behind
    assert stat.S_IMODE((push_dir / push_keys.KEY_NAME).stat().st_mode) == 0o600
    assert stat.S_IMODE(push_dir.stat().st_mode) == 0o700
    assert push_keys.public_key(push_dir) == keys.pop()   # reused on restart


def test_loose_permissions_are_tightened(tmp_path):
    push_dir = tmp_path / 'push'
    push_keys.ensure_key(push_dir)
    os.chmod(push_dir / push_keys.KEY_NAME, 0o644)
    os.chmod(push_dir, 0o755)
    push_keys.ensure_key(push_dir)
    assert stat.S_IMODE((push_dir / push_keys.KEY_NAME).stat().st_mode) == 0o600
    assert stat.S_IMODE(push_dir.stat().st_mode) == 0o700


def test_a_restored_key_keeps_the_same_public_key(tmp_path):
    first = push_keys.public_key(tmp_path / 'a')
    backup = (tmp_path / 'a' / push_keys.KEY_NAME).read_bytes()
    (tmp_path / 'b').mkdir(mode=0o700)
    (tmp_path / 'b' / push_keys.KEY_NAME).write_bytes(backup)
    os.chmod(tmp_path / 'b' / push_keys.KEY_NAME, 0o600)
    assert push_keys.public_key(tmp_path / 'b') == first


# ------------------------------------------------------------- the wording

@pytest.mark.parametrize('item, expected', [
    ({'kind': 'reminder', 'detail': 'Take out the bins'}, 'Reminder: Take out the bins'),
    ({'kind': 'due', 'detail': '2026-12-04', 'card_title': 'Taxes'}, '“Taxes” is due today'),
    ({'kind': 'due', 'detail': '2026-12-05', 'card_title': 'Taxes'}, '“Taxes” is due tomorrow'),
    ({'kind': 'due', 'detail': '2026-12-03', 'card_title': 'Taxes'}, '“Taxes” was due yesterday'),
    ({'kind': 'due', 'detail': '2026-12-11', 'card_title': 'Taxes'}, '“Taxes” is due on Fri, Dec 11'),
    ({'kind': 'due', 'detail': '2027-01-08', 'card_title': 'Taxes'}, '“Taxes” is due on Fri, Jan 8, 2027'),
    ({'kind': 'mention', 'actor': 'bob', 'card_title': 'Gate'}, 'bob mentioned you on “Gate”'),
    ({'kind': 'comment', 'actor': 'bob', 'actor_name': 'Bob B', 'card_title': 'Gate'},
     'Bob B commented on your task “Gate”'),
    ({'kind': 'assigned', 'actor': 'bob', 'card_title': 'Gate'}, 'bob assigned you “Gate”'),
    ({'kind': 'moved', 'actor': 'bob', 'card_title': 'Gate', 'detail': 'Done'}, 'bob moved your task “Gate” to Done'),
    ({'kind': 'watch', 'actor': 'bob', 'card_title': 'Gate', 'detail': 'commented'}, 'bob commented on “Gate”'),
    ({'kind': 'watch', 'actor': 'bob', 'card_title': 'Gate', 'detail': 'moved:Done;assigned:;due:2026-12-11'},
     'bob changed “Gate”: moved to Done, unassigned, due Fri, Dec 11'),
    ({'kind': 'watch_added', 'actor': 'bob', 'card_title': 'Gate'}, 'bob added you as a watcher on “Gate”'),
    ({'kind': 'epic_assigned', 'actor': 'bob', 'epic_title': 'Garden'}, 'bob made you the owner of the project “Garden”'),
    ({'kind': 'certificate', 'detail': '30 2029-03-06 self-signed AB:CD'},
     'The HTTPS certificate expires on 2029-03-06.'),
    ({'kind': 'automation', 'actor': 'ai', 'actor_key': 'pihole', 'card_title': 'DNS', 'detail': 'critical'},
     'ai (pihole) flagged a critical finding: “DNS”'),
    ({'kind': 'automation', 'actor': 'ai', 'card_title': 'DNS', 'detail': 'fixed'}, 'ai reports this fixed: “DNS”'),
    ({'kind': 'mention', 'card_title': None}, 'Someone mentioned you on “a deleted card”'),
])
def test_wording_matches_the_bell(item, expected):
    assert push.describe(item, '2026-12-04') == expected


# ------------------------------------------------- which kinds reach the phone

def kinds_sent(push_on, phone):
    return [message['body'] for message in push_on.to(phone)]


def test_preferences_defaults_and_choices(app, people):
    alice, admin = people['alice'], people['admin']
    types = {t['key']: t for t in alice.get('/api/push/preferences').json['types']}
    assert 'certificate' not in types                    # admins only
    assert 'certificate' in {t['key'] for t in admin.get('/api/push/preferences').json['types']}
    assert not types['moved']['enabled'] and not types['watch_change']['enabled']
    assert all(t['enabled'] for key, t in types.items() if key not in ('moved', 'watch_change'))
    changed = alice.put('/api/push/preferences', json={'moved': True, 'mention': False})
    assert changed.status_code == 200
    now = {t['key']: t['enabled'] for t in changed.json['types']}
    assert now['moved'] is True and now['mention'] is False and now['comment'] is True
    # Others keep their own.
    assert {t['key']: t['enabled'] for t in people['bob'].get('/api/push/preferences').json['types']}['mention']


@pytest.mark.parametrize('body', [{}, {'nope': True}, {'mention': 'yes'}, {'certificate': False}, ['mention']])
def test_bad_preferences_are_refused(app, people, body):
    assert people['alice'].put('/api/push/preferences', json=body).status_code == 400


def test_turned_off_kinds_stay_in_the_bell_but_not_on_the_phone(app, people, push_on, conn):
    alice, bob = people['alice'], people['bob']
    phone = Phone('alice')
    subscribe(alice, phone)
    card = card_for(alice, title='Fix the fence')
    bob.patch(f"/api/cards/{card['id']}", json={'status': 'in_progress', 'position': 0})   # moved: off by default
    alice.put('/api/push/preferences', json={'comment': False})
    comment(people, card, 'Picked up the boards')                                        # comment: turned off
    comment(people, card, '@alice can you check?')                                       # mention: on
    tick(conn, app)
    bodies = kinds_sent(push_on, phone)
    assert len(bodies) == 1 and bodies[0].startswith('bob mentioned you on')
    bell = alice.get('/api/notifications').json['items']
    assert {'moved', 'comment', 'mention'} <= {item['kind'] for item in bell}


def test_turning_a_kind_on_sends_it_from_then_on(app, people, push_on, conn):
    alice, bob = people['alice'], people['bob']
    phone = Phone('alice')
    subscribe(alice, phone)
    card = card_for(alice)
    alice.put('/api/push/preferences', json={'moved': True})
    bob.patch(f"/api/cards/{card['id']}", json={'status': 'in_progress', 'position': 0})
    tick(conn, app)
    assert len(kinds_sent(push_on, phone)) == 1 and 'moved your task' in kinds_sent(push_on, phone)[0]


def test_watched_cards_comments_on_changes_off(app, people, push_on, conn):
    alice, bob = people['alice'], people['bob']
    phone = Phone('alice')
    subscribe(alice, phone)
    card = card_for(bob, title='Paint the shed')                         # bob owns it
    assert alice.post(f"/api/cards/{card['id']}/watchers").status_code == 201
    people['admin'].patch(f"/api/cards/{card['id']}", json={'status': 'in_progress', 'position': 0})
    comment(people, card, 'Bought the paint', who='admin')
    tick(conn, app)
    bodies = kinds_sent(push_on, phone)
    assert len(bodies) == 1 and 'commented on “Paint the shed”' in bodies[0]
