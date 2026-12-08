"""Times and dates, in the formats the database stores."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from homebase import config


def utcnow_iso() -> str:
    """Current UTC time as ISO-8601 (portable between SQLite and Postgres)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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
