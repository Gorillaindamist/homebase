"""Moving a card into In Progress fills an empty start date with today."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from homebase import config, database
from homebase.app import create_app
from homebase.features import cards
from homebase.features.api_keys import create_api_key


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    monkeypatch.setattr(config, 'TIMEZONE', ZONE)   # UTC+14: "today" differs from UTC for half the day
    app = create_app(tmp_path / 'test.db')
    app.config['TESTING'] = True
    result = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
    assert result.exit_code == 0, result.output
    conn = database.connect(app.config['DATABASE_PATH'])
    key = create_api_key(conn, 1, 'admin')[0]
    conn.close()
    return app.test_client(), {'Authorization': f'Bearer {key}'}


def new(client, h, **fields):
    return client.post('/api/cards', json={'title': 't', **fields}, headers=h).json


ZONE = 'Pacific/Kiritimati'


def today():
    return datetime.now(ZoneInfo(ZONE)).date().isoformat()


def test_drag_into_in_progress_sets_start_date(ctx):
    client, h = ctx
    card = new(client, h)
    assert card['start_date'] is None
    moved = client.patch(f'/api/cards/{card["id"]}', json={'status': 'in_progress', 'position': 0}, headers=h).json
    assert moved['start_date'] == today()


def test_edit_status_to_in_progress_sets_start_date(ctx):
    client, h = ctx
    card = new(client, h)
    # The edit dialog sends every field, with an empty start date as null.
    updated = client.put(f'/api/cards/{card["id"]}',
                         json={'title': 't', 'status': 'in_progress', 'start_date': None}, headers=h).json
    assert updated['start_date'] == today()


def test_created_in_progress_gets_start_date(ctx):
    client, h = ctx
    assert new(client, h, status='in_progress')['start_date'] == today()


def test_existing_start_date_is_kept(ctx):
    client, h = ctx
    card = new(client, h, start_date='2026-01-15')
    moved = client.patch(f'/api/cards/{card["id"]}', json={'status': 'in_progress', 'position': 0}, headers=h).json
    assert moved['start_date'] == '2026-01-15'
    other = new(client, h)
    updated = client.put(f'/api/cards/{other["id"]}', json={'status': 'in_progress', 'start_date': '2027-03-01'},
                         headers=h).json
    assert updated['start_date'] == '2027-03-01'


def test_other_moves_leave_start_date_alone(ctx):
    client, h = ctx
    card = new(client, h)
    assert client.patch(f'/api/cards/{card["id"]}', json={'status': 'done', 'position': 0}, headers=h).json['start_date'] is None
    # Reordering inside In Progress, or editing a card already there, doesn't refill a cleared date.
    started = new(client, h, status='in_progress')
    cleared = client.put(f'/api/cards/{started["id"]}', json={'start_date': None}, headers=h).json
    assert cleared['start_date'] is None
    client.patch(f'/api/cards/{started["id"]}', json={'position': 0}, headers=h)
    assert client.get(f'/api/cards/{started["id"]}', headers=h).json['start_date'] is None


def test_today_uses_the_configured_time_zone(monkeypatch):
    monkeypatch.setattr(config, 'TIMEZONE', 'Pacific/Kiritimati')   # UTC+14
    assert cards.today_local() == datetime.now(ZoneInfo('Pacific/Kiritimati')).date().isoformat()
    monkeypatch.setattr(config, 'TIMEZONE', 'Not/AZone')
    assert cards.today_local() == datetime.now(ZoneInfo('UTC')).date().isoformat()
