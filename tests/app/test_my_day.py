"""My day: one date, the server's, for everything it counts."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from helpers import add_user, admin_session, bearer, key_for
from homebase import config, database
from homebase.features.my_day import my_day

CHICAGO, UTC = ZoneInfo('America/Chicago'), ZoneInfo('UTC')
# Saturday 8 PM in Tennessee, already Sunday in UTC.
EVENING = datetime(2026, 12, 12, 20, 0, tzinfo=CHICAGO)
AFTERNOON_UTC, EVENING_UTC = '2026-12-12T20:00:00Z', '2026-12-13T01:30:00Z'   # 2 PM and 7:30 PM


@pytest.fixture
def day(app):
    admin = admin_session(app)
    conn = database.connect(app.config['DATABASE_PATH'])

    class Day:
        def card(self, status='todo', due=None, done_at=None, **over):
            row = {'title': 't', 'status': status, 'created_at': 'x', 'updated_at': 'x', 'owner_id': 1, 'due_date': due,
                   'completed_at': done_at, **over}
            return conn.execute(f"INSERT INTO cards ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", [*row.values()]).lastrowid

        def reminder(self, on, done_at=None, last_done_at=None):
            conn.execute("INSERT INTO reminders (user_id, title, remind_on, created_at, done_at, last_done_at) "
                         "VALUES (1, 'r', ?, 'x', ?, ?)", (on, done_at, last_done_at))

        def numbers(self, now=EVENING):
            conn.commit()
            seen = my_day(conn, 1, now)
            assert seen['total'] == seen['completed'] + seen['remaining']
            return [seen[key] for key in ('total', 'in_progress', 'completed', 'remaining', 'completion_percent')]
    made = Day()
    made.conn, made.admin = conn, admin
    yield made
    conn.close()


def test_a_card_in_the_afternoon_and_a_reminder_in_the_evening_are_one_day(day):
    day.card('done', done_at=AFTERNOON_UTC)
    day.reminder('2026-12-12', done_at=EVENING_UTC)
    day.reminder('2026-12-19', last_done_at=EVENING_UTC)   # a repeating one, ticked
    day.card(due='2026-12-12')
    assert day.numbers() == [4, 0, 3, 1, 75]
    # A server on UTC is on Sunday: still one date for all of it, so the afternoon's card is yesterday's.
    assert day.numbers(EVENING.astimezone(UTC)) == [3, 0, 2, 1, 66]


def test_what_counts_as_today(day):
    day.card(due='2026-12-11')                    # overdue
    day.card(due='2026-12-13')                    # tomorrow: no
    day.card()                                    # no date: no
    day.card('in_progress', due='2027-01-30')     # in progress, whenever it's due
    day.reminder('2026-12-12')
    day.reminder('2026-12-13')                    # tomorrow: no
    day.reminder('2026-12-01', done_at='2026-12-11T18:00:00Z')   # done yesterday: no
    assert day.numbers() == [3, 1, 0, 3, 0]


def test_what_is_not_yours_or_not_a_task_is_left_out(day, app):
    other = add_user(app, day.admin, 'bob')['id']
    day.card('in_progress', owner_id=other)
    day.card('in_progress', owner_id=None)
    day.card('in_progress', deleted_at='x')
    day.card('in_progress', archived_at='x')
    waiting, accepted = day.card('in_progress'), day.card('in_progress')
    for card, reviewed in ((waiting, None), (accepted, 'x')):   # in the Automation inbox; accepted onto the board
        day.conn.execute("INSERT INTO automation_findings (card_id, source, fingerprint, severity, first_seen, last_seen, reviewed_at) "
                         "VALUES (?, 's', ?, 'low', 'x', 'x', ?)", (card, str(card), reviewed))
    assert day.numbers() == [1, 1, 0, 1, 0]


def test_an_empty_day_and_the_api(day, app, monkeypatch):
    assert day.numbers() == [0, 0, 0, 0, 0]
    monkeypatch.setattr(config, 'TIMEZONE', 'America/Chicago')
    seen = app.test_client().get('/api/home/my-day', headers=bearer(key_for(app, 'admin'))).json
    assert seen['timezone'] == 'America/Chicago' and len(seen['date']) == 10
    assert set(seen) == {'date', 'timezone', 'total', 'in_progress', 'completed', 'remaining', 'completion_percent'}
