from datetime import datetime, timedelta, timezone

import pytest

from helpers.date_helper import DateHelper


def test_now_is_aware_and_utc():
    assert DateHelper.now().tzinfo == timezone.utc


def test_as_utc_reads_a_naive_value_as_utc():
    assert DateHelper.as_utc(datetime(2026, 1, 1, 12)) == datetime(2026, 1, 1, 12, tzinfo=timezone.utc)


def test_as_utc_converts_an_offset():
    value = datetime(2026, 1, 1, 12, tzinfo=timezone(timedelta(hours=-3)))

    assert DateHelper.as_utc(value) == datetime(2026, 1, 1, 15, tzinfo=timezone.utc)


def test_as_utc_keeps_none():
    assert DateHelper.as_utc(None) is None
    assert DateHelper.naive_utc(None) is None


def test_naive_utc_drops_the_offset():
    value = datetime(2026, 1, 1, 12, tzinfo=timezone(timedelta(hours=-3)))

    assert DateHelper.naive_utc(value) == datetime(2026, 1, 1, 15)


def test_add_months_clamps_to_the_last_day():
    assert DateHelper.add_months(datetime(2026, 1, 31), 1) == datetime(2026, 2, 28)


def test_add_months_rolls_the_year():
    assert DateHelper.add_months(datetime(2026, 12, 15), 2) == datetime(2027, 2, 15)


@pytest.mark.parametrize("unit,value,expected", [("day", 3, datetime(2026, 1, 4)), ("week", 2, datetime(2026, 1, 15)), ("month", 1, datetime(2026, 2, 1)), ("year", 1, datetime(2027, 1, 1))])
def test_add_interval(unit, value, expected):
    assert DateHelper.add_interval(datetime(2026, 1, 1), unit, value) == expected
