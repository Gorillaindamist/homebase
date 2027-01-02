"""Weather: the admin picks the house's place, the checks container fetches the forecast, Home shows it."""
import json

import pytest

from helpers import add_user, admin_session, bearer, sign_in
from homebase.common.exchange import write
from homebase.features import weather
from homebase.system import checks

PLACE = {'name': 'Springfield, Illinois, US', 'latitude': 39.78, 'longitude': -89.65, 'units': 'fahrenheit'}
FORECAST = {'fetched_at': 1000, 'temperature': 42, 'code': 3,
            'days': [{'date': '2026-12-18', 'code': 3, 'high': 51, 'low': 38, 'rain': 20}]}


@pytest.fixture
def site(make_app, tmp_path):
    app = make_app(CHECKS_DIR=tmp_path / 'checks')
    return app, sign_in(app), tmp_path / 'checks'


def test_nothing_until_an_admin_sets_a_place(site):
    _app, browser, _shared = site
    assert browser.get('/api/weather').json == {'place': None, 'reading': None}


def test_the_place_is_rounded_and_handed_to_the_container(site):
    app, browser, shared = site
    saved = browser.put('/api/weather/place', json=PLACE)
    assert saved.status_code == 200
    place = {**PLACE, 'latitude': 39.8, 'longitude': -89.7}   # about 10 km: the town, not the house
    assert saved.json == {'place': place, 'reading': None}
    assert json.loads((shared / 'weather-place.json').read_text()) == place
    # Everyone sees it once the container has fetched, only for the place set now.
    write(shared / 'weather.json', {'place': place, 'forecast': FORECAST})
    alice = add_user(app, admin_session(app), 'alice')['key']
    assert app.test_client().get('/api/weather', headers=bearer(alice)).json == {'place': place, 'reading': FORECAST}
    write(shared / 'weather.json', {'place': {**place, 'name': 'Elsewhere'}, 'forecast': FORECAST})
    assert browser.get('/api/weather').json['reading'] is None


def test_a_bad_reading_in_the_shared_folder_is_ignored(site):
    _app, browser, shared = site
    place = browser.put('/api/weather/place', json=PLACE).json['place']
    write(shared / 'weather.json', {'place': place, 'forecast': {'temperature': 'hot'}})
    assert browser.get('/api/weather').json['reading'] is None


def test_turning_it_off_forgets_the_place_and_the_reading(site):
    _app, browser, shared = site
    place = browser.put('/api/weather/place', json=PLACE).json['place']
    write(shared / 'weather.json', {'place': place, 'forecast': FORECAST})
    assert browser.delete('/api/weather/place').status_code == 204
    assert browser.get('/api/weather').json == {'place': None, 'reading': None}
    assert not (shared / 'weather-place.json').exists() and not (shared / 'weather.json').exists()


@pytest.mark.parametrize('body, message', [
    ({**PLACE, 'units': 'kelvin'}, 'units'),
    ({**PLACE, 'latitude': 'north'}, 'numbers'),
    ({**PLACE, 'latitude': 91}, '-90 to 90'),
    ({**PLACE, 'name': ''}, 'name'),
])
def test_bad_places_are_refused(site, body, message):
    _app, browser, _shared = site
    refused = browser.put('/api/weather/place', json=body)
    assert refused.status_code == 400 and message in refused.json['error']


def test_search_lists_matching_towns(site, monkeypatch):
    _app, browser, _shared = site
    monkeypatch.setattr(weather, '_get', lambda url, params: {'results': [
        {'name': 'Springfield', 'admin1': 'Illinois', 'country_code': 'US', 'latitude': 39.80172, 'longitude': -89.64371}]})
    assert browser.get('/api/weather/places?q=Springfield').json == [
        {'name': 'Springfield, Illinois, US', 'latitude': 39.8, 'longitude': -89.6}]


def test_search_says_when_the_service_cant_be_reached(site, monkeypatch):
    _app, browser, _shared = site

    def offline(url, params):
        raise OSError('no network')
    monkeypatch.setattr(weather, '_get', offline)
    refused = browser.get('/api/weather/places?q=Springfield')
    assert refused.status_code == 400 and 'internet' in refused.json['error']


def test_the_container_fetches_on_a_schedule_and_keeps_the_last_reading_offline(tmp_path):
    shared = tmp_path / 'checks'
    calls = []

    def fetch(place):
        calls.append(place)
        if len(calls) == 2:
            raise OSError('no network')
        return {**FORECAST, 'days': FORECAST['days'] * 5, 'fetched_at': 0}
    fetcher = weather.Fetcher(shared, fetch)
    fetcher.tick(now=0)
    assert calls == []                                   # no place set: nothing to fetch
    write(shared / 'weather-place.json', PLACE)
    fetcher.tick(now=0)
    fetcher.tick(now=60)
    assert len(calls) == 1                               # fresh for 30 minutes
    fetcher.tick(now=31 * 60)
    assert len(calls) == 2 and json.loads((shared / 'weather.json').read_text())['forecast']['fetched_at'] == 0
    fetcher.tick(now=32 * 60)
    assert len(calls) == 2                               # failed: wait a few minutes before trying again
    fetcher.tick(now=37 * 60)
    assert len(calls) == 3
    write(shared / 'weather-place.json', {**PLACE, 'name': 'Elsewhere'})
    fetcher.tick(now=38 * 60)
    assert len(calls) == 4                               # a new place: at once


def test_a_forecast_with_fewer_days_is_fetched_again_at_once(tmp_path):
    shared = tmp_path / 'checks'
    write(shared / 'weather-place.json', PLACE)
    write(shared / 'weather.json', {'place': PLACE, 'forecast': {**FORECAST, 'days': FORECAST['days'] * 3}})
    full = {**FORECAST, 'days': FORECAST['days'] * 5}
    weather.Fetcher(shared, lambda place: full).tick(now=FORECAST['fetched_at'] + 60)
    assert json.loads((shared / 'weather.json').read_text())['forecast'] == full


def test_a_damaged_reading_is_fetched_again(tmp_path):
    shared = tmp_path / 'checks'
    write(shared / 'weather-place.json', PLACE)
    write(shared / 'weather.json', {'place': PLACE, 'forecast': None})
    weather.Fetcher(shared, lambda place: FORECAST).tick(now=0)
    assert json.loads((shared / 'weather.json').read_text())['forecast'] == FORECAST


def test_the_checks_container_runs_it_each_round(tmp_path, monkeypatch):
    monkeypatch.setattr(weather, 'forecast', lambda place: FORECAST)
    runner = checks.Runner(tmp_path / 'checks', tmp_path / 'keys')
    runner.weather.fetch = weather.forecast
    write(tmp_path / 'checks' / 'weather-place.json', PLACE)
    runner.round()
    assert json.loads((tmp_path / 'checks' / 'weather.json').read_text()) == {'place': PLACE, 'forecast': FORECAST}


def test_the_forecast_is_five_days_with_the_chance_of_rain(monkeypatch):
    asked = {}

    def answer(_url, params):
        asked.update(params)
        days = [f'2026-12-{18 + n}' for n in range(5)]
        return {'current': {'temperature_2m': 41.6, 'weather_code': 3}, 'daily': {
            'time': days, 'weather_code': [61] * 5, 'temperature_2m_max': [50.4] * 5, 'temperature_2m_min': [38.2] * 5,
            'precipitation_probability_max': [70, 0, 10, 20, None]}}
    monkeypatch.setattr(weather, '_get', answer)
    found = weather.forecast(PLACE)
    assert (asked['forecast_days'], asked['temperature_unit'], asked['latitude']) == (5, 'fahrenheit', 39.78)
    assert found['temperature'] == 42 and found['days'][0] == {'date': '2026-12-18', 'code': 61, 'high': 50, 'low': 38, 'rain': 70}
    assert [day['rain'] for day in found['days']] == [70, 0, 10, 20, None]
    assert weather._clean(found) == found
