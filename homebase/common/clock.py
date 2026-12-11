"""Times and dates, in the formats the database stores."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from homebase import config


# How the database stores a moment. database.py's migration spells it out
# again, so it doesn't import config.
ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def utcnow_iso() -> str:
    """Current UTC time as ISO-8601 (portable between SQLite and Postgres)."""
    return iso(datetime.now(timezone.utc))


def iso(moment: datetime) -> str:
    """A moment as the database stores it. A naive one is taken to be UTC already."""
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime(ISO_FORMAT)


def parse_iso(text: str) -> datetime:
    """A stored moment back as an aware UTC datetime. ValueError if it isn't one."""
    return datetime.strptime(text, ISO_FORMAT).replace(tzinfo=timezone.utc)


def now_local() -> datetime:
    """The current time in config.TIMEZONE, falling back to UTC."""
    try:
        zone = ZoneInfo(config.TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        zone = timezone.utc
    return datetime.now(zone)


def today_local() -> str:
    """Today's date (YYYY-MM-DD) in config.TIMEZONE, falling back to UTC."""
    return now_local().date().isoformat()
