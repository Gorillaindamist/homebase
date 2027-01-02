"""Weather for the house: one place, set by an admin, shown on Home (and later on dashboards).

The place lives in app_settings and is copied into the shared folder (CHECKS_DIR/weather-place.json),
where the checks container picks it up: it fetches the forecast from Open-Meteo every
FETCH_MINUTES and leaves it in CHECKS_DIR/weather.json. The browser never calls out, and if
the internet is down Home shows the last reading and how old it is.

Open-Meteo needs no key and no account. The place is rounded to 0.1 degree (about 10 km),
so what leaves the house is roughly the town, not the address.
"""

import json
import logging
import sqlite3
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

from homebase.common.errors import ValidationError
from homebase.common.exchange import read_json, write

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
DAYS = 5                   # further ahead is mostly a guess; each person picks how many Home shows
FETCH_MINUTES = 30
RETRY_MINUTES = 5
TIMEOUT = 10
UNITS = ("fahrenheit", "celsius")
logger = logging.getLogger("homebase.weather")


def _get(url: str, params: dict) -> Any:
    request = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers={"User-Agent": "Homebase"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


# ---- the place (web app) ----

def get_place(conn: sqlite3.Connection) -> Optional[dict]:
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'weather'").fetchone()
    return json.loads(row["value"]) if row else None


def search(query: Any) -> list[dict]:
    """Up to 5 places matching a town's name, for the admin to pick from."""
    if not isinstance(query, str) or not query.strip():
        raise ValidationError("Type a town or city.")
    try:
        found = _get(GEOCODE_URL, {"name": query.strip()[:100], "count": 5, "language": "en", "format": "json"})
    except Exception as exc:
        raise ValidationError(f"Couldn't reach the weather service ({type(exc).__name__}). Is the internet up?")
    return [{"name": ", ".join(part for part in (p.get("name"), p.get("admin1"), p.get("country_code")) if part),
             "latitude": round(p["latitude"], 1), "longitude": round(p["longitude"], 1)}
            for p in found.get("results") or []]


def set_place(conn: sqlite3.Connection, data: dict, shared: Path) -> dict:
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise ValidationError("name must be the place's name, as the search gave it.")
    try:
        latitude, longitude = float(data["latitude"]), float(data["longitude"])
    except (KeyError, TypeError, ValueError):
        raise ValidationError("latitude and longitude must be numbers.")
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValidationError("latitude must be -90 to 90, and longitude -180 to 180.")
    units = data.get("units", "fahrenheit")
    if units not in UNITS:
        raise ValidationError("units must be fahrenheit or celsius.")
    place = {"name": name.strip(), "latitude": round(latitude, 1), "longitude": round(longitude, 1), "units": units}
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('weather', ?) "
                 "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (json.dumps(place),))
    conn.commit()
    write(shared / "weather-place.json", place)
    return place


def clear_place(conn: sqlite3.Connection, shared: Path) -> None:
    conn.execute("DELETE FROM app_settings WHERE key = 'weather'")
    conn.commit()
    (shared / "weather-place.json").unlink(missing_ok=True)
    (shared / "weather.json").unlink(missing_ok=True)


def current(conn: sqlite3.Connection, shared: Path) -> dict:
    """What Home shows: {"place": ... or None, "reading": ... or None}. The reading only counts
    for the place set now; the page says how old it is (fetched_at)."""
    place = get_place(conn)
    if place and read_json(shared / "weather-place.json") != place:
        write(shared / "weather-place.json", place)   # a restored database, or a new shared folder
    saved = read_json(shared / "weather.json") if place else None
    reading = _clean(saved.get("forecast")) if saved and saved.get("place") == place else None
    return {"place": place, "reading": reading}


def _clean(forecast: Any) -> Optional[dict]:
    """The container's reading, only if it has the expected shape (the web app trusts nothing in the shared folder)."""
    def number(value):
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    try:
        days = [{"date": str(d["date"])[:10], "code": int(d["code"]), "high": number(d["high"]), "low": number(d["low"]),
                 "rain": number(d.get("rain"))}
                for d in forecast["days"][:DAYS]]
        clean = {"fetched_at": int(forecast["fetched_at"]), "temperature": number(forecast["temperature"]),
                 "code": int(forecast["code"]), "days": days}
    except (KeyError, TypeError, ValueError):
        return None
    return clean if clean["temperature"] is not None else None


# ---- fetching (the checks container) ----

def forecast(place: dict) -> dict:
    """Now, and DAYS days from today, in the place's units. rain: the chance of it, in percent."""
    answer = _get(FORECAST_URL, {
        "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto", "forecast_days": DAYS,
        "temperature_unit": place["units"], "current": "temperature_2m,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
    })
    now, daily = answer["current"], answer["daily"]
    return {
        "fetched_at": int(time.time()),
        "temperature": round(now["temperature_2m"]),
        "code": now["weather_code"],
        "days": [{"date": date, "code": code, "high": round(high), "low": round(low), "rain": rain}
                 for date, code, high, low, rain in zip(daily["time"], daily["weather_code"],
                                                  daily["temperature_2m_max"], daily["temperature_2m_min"],
                                                        daily["precipitation_probability_max"])],
    }


class Fetcher:
    """Called every round of checks; fetches when the reading is old or the place changed."""

    def __init__(self, shared: Path, fetch=forecast):
        self.shared, self.fetch, self.tried = Path(shared), fetch, (None, 0.0)   # (place, when) of the last try

    def tick(self, now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        place = read_json(self.shared / "weather-place.json")
        if not place:
            return
        saved = read_json(self.shared / "weather.json")
        reading = _clean(saved.get("forecast")) if saved and saved.get("place") == place else None
        # Fewer days: saved by an older version, so don't wait for it to age.
        fresh = reading and len(reading["days"]) == DAYS and now - reading["fetched_at"] < FETCH_MINUTES * 60
        if fresh or (self.tried[0] == place and now - self.tried[1] < RETRY_MINUTES * 60):
            return
        self.tried = (place, now)
        try:
            write(self.shared / "weather.json", {"place": place, "forecast": self.fetch(place)})
        except Exception as exc:   # no internet: keep the last reading, try again in a few minutes
            logger.warning("Weather fetch failed: %s", type(exc).__name__)
