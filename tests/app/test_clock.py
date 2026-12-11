"""The one place a moment is turned into the stored text and back."""
from datetime import datetime, timedelta, timezone

import pytest

from homebase.common.clock import iso, parse_iso


def test_round_trip_in_utc():
    moment = datetime(2026, 12, 10, 14, 5, 9, tzinfo=timezone.utc)
    assert iso(moment) == '2026-12-10T14:05:09Z'
    assert parse_iso('2026-12-10T14:05:09Z') == moment


def test_other_zones_become_utc_and_naive_is_taken_as_utc():
    eastern = timezone(timedelta(hours=-5))
    assert iso(datetime(2026, 12, 10, 9, 5, 9, tzinfo=eastern)) == '2026-12-10T14:05:09Z'
    assert iso(datetime(2026, 12, 10, 14, 5, 9)) == '2026-12-10T14:05:09Z'


def test_parse_refuses_other_text():
    with pytest.raises(ValueError):
        parse_iso('2026-12-10 14:05:09')
