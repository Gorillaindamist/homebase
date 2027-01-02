"""The rain flag: the AI says which tasks are outdoor work, Homebase compares dates and forecast."""
import json
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest

from helpers import sign_in
from homebase import database
from homebase.common.clock import now_local
from homebase.common.exchange import write
from homebase.features import ai_servers, outdoor
from homebase.system import scheduler

PLACE = {'name': 'Springfield', 'latitude': 39.8, 'longitude': -89.6, 'units': 'fahrenheit'}


def day(n):
    return (now_local().date() + timedelta(days=n)).isoformat()


@pytest.fixture
def site(make_app, tmp_path, monkeypatch):
    """The app, rain on the third of five days, and an AI that calls everything with "tree" outdoor work."""
    shared = tmp_path / 'checks'
    app = make_app(CHECKS_DIR=shared)
    admin = sign_in(app)
    admin.put('/api/weather/place', json=PLACE)

    def forecast(chances=(0, 10, 80, 40, None), age=0):
        write(shared / 'weather.json', {'place': PLACE, 'forecast': {
            'fetched_at': int(time.time()) - age, 'temperature': 50, 'code': 3,
            'days': [{'date': day(n), 'code': 61, 'high': 50, 'low': 40, 'rain': chance} for n, chance in enumerate(chances)]}})
    forecast()
    asked = []

    def complete(_server, messages, _tools, _timeout):
        listed = messages[1]['content'].split('\n')
        asked.append(listed)
        return {'content': 'OUTDOOR: ' + (', '.join(line.split('.')[0] for line in listed if 'tree' in line) or 'none'), 'tool_calls': []}
    monkeypatch.setattr(ai_servers, 'complete', complete)
    monkeypatch.setattr(ai_servers, 'pick', lambda _conn, _id: {'id': 1})
    worker = scheduler.Scheduler(tmp_path / 'test.db', push_dir=tmp_path / 'push', app=app)

    def add(title, due, **more):
        return admin.post('/api/cards', json={'title': title, 'due_date': due, **more}).json['id']

    def tick():
        worker.tick()
        if worker.sorting:
            worker.sorting.join(5)

    def rain():
        return {card['title']: card['rain'] and card['rain']['chance'] for card in admin.get('/api/cards').json}
    yield SimpleNamespace(admin=admin, forecast=forecast, asked=asked, add=add, tick=tick, rain=rain)
    worker.release()


def test_an_outdoor_task_due_on_a_rainy_day_is_flagged(site):
    site.add('Trim tree', day(2))
    site.add('Pay bills', day(2))
    site.add('Plant a tree', day(1))               # dry
    site.add('Paint the tree house', day(4))       # chance not known
    site.add('Water the tree', day(2), status='done')
    assert set(site.rain().values()) == {None}     # the AI hasn't said anything yet
    site.tick()
    assert site.asked == [['1. Trim tree', '2. Pay bills']]   # only what is due on a rainy day
    assert site.rain() == {'Trim tree': 80, 'Pay bills': None, 'Plant a tree': None, 'Paint the tree house': None, 'Water the tree': None}
    assert site.admin.get('/api/cards/1').json['rain'] == {'chance': 80, 'code': 61}
    site.tick()
    assert len(site.asked) == 1               # and only once


def test_the_flag_follows_the_date_the_forecast_and_the_name(site):
    card = site.add('Trim tree', day(2))
    site.tick()
    site.admin.put(f'/api/cards/{card}', json={'title': 'Trim tree', 'due_date': day(1)})
    assert site.rain() == {'Trim tree': None}
    site.admin.put(f'/api/cards/{card}', json={'title': 'Trim tree', 'due_date': day(2)})
    assert site.rain() == {'Trim tree': 80}
    site.forecast((0, 0, 49, 0, 0))
    assert site.rain() == {'Trim tree': None}
    site.forecast(age=25 * 3600)              # no internet since yesterday: no guessing
    assert site.rain() == {'Trim tree': None}
    site.forecast()
    site.admin.put(f'/api/cards/{card}', json={'title': 'Order tree food', 'due_date': day(2)})
    assert site.rain() == {'Order tree food': None}   # asked again first
    site.tick()
    assert len(site.asked) == 2


def test_an_ai_that_fails_is_left_alone_for_a_while(site, monkeypatch):
    site.add('Trim tree', day(2))
    tries = []
    monkeypatch.setattr(ai_servers, 'complete', lambda *_: tries.append(1) or {'content': 'Hm.', 'tool_calls': []})
    site.tick()
    site.tick()
    assert len(tries) == 1 and site.rain() == {'Trim tree': None}


def test_nothing_is_asked_without_an_ai_or_a_forecast(site, monkeypatch):
    site.add('Trim tree', day(2))
    site.forecast(())
    site.tick()
    site.forecast()
    monkeypatch.setattr(ai_servers, 'pick', lambda _conn, _id: None)
    site.tick()
    assert site.asked == []


def test_a_task_deleted_while_the_ai_thinks_is_skipped(site, tmp_path):
    with database.connect(tmp_path / 'test.db') as conn:
        outdoor.sort(conn, [{'id': 999, 'title': 'Trim tree', 'category': None, 'epic_title': None}])
        assert conn.execute('SELECT COUNT(*) FROM outdoor_tasks').fetchone()[0] == 0


def test_the_briefing_is_told_about_rain_and_the_driest_day(site, monkeypatch):
    site.add('Trim tree', day(2))
    site.tick()
    sent = []
    monkeypatch.setattr(ai_servers, 'complete', lambda _s, messages, *_: sent.append(messages[1]['content']) or {'content': 'Rain.\nPEEK: none', 'tool_calls': []})
    assert site.admin.post('/api/assistant/briefing').status_code == 200
    facts = json.loads(sent[0].split('The facts:\n')[1])
    [flagged] = facts['outdoor_tasks_due_in_the_rain']
    assert (flagged['task'], flagged['chance_of_rain']) == ('Trim tree', '80%')
    assert flagged['due'].endswith(day(2)) and flagged['driest_day'].endswith(day(0))   # 0%, though tomorrow is dry too
