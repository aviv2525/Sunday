"""Unit tests for the shared flexible date parser (utils/flexible_date.py),
used by both shift_submission_service.py and weekly_performance_service.py.
"""
from datetime import date

import pytest

from utils.flexible_date import parse_flexible_date


def test_iso_format_parsed():
    assert parse_flexible_date("2026-07-13") == date(2026, 7, 13)


def test_unambiguous_us_style_date_parsed():
    # 13 can't be a month, so M/D/YYYY is the only valid reading.
    assert parse_flexible_date("7/13/2026") == date(2026, 7, 13)


def test_single_digit_month_and_day_us_style_parsed():
    assert parse_flexible_date("12/31/2099") == date(2099, 12, 31)


def test_both_parts_valid_month_defaults_to_month_first():
    # "7/6/2026" could theoretically be July 6th or June 7th, but every
    # slash-date this project has ever produced is Excel's M/D/YYYY -- so
    # this resolves as July 6th rather than being rejected.
    assert parse_flexible_date("7/6/2026") == date(2026, 7, 6)


def test_invalid_month_position_raises():
    with pytest.raises(ValueError, match="not a valid ISO date"):
        parse_flexible_date("13/7/2026")


def test_garbage_string_raises():
    with pytest.raises(ValueError, match="not a valid ISO date"):
        parse_flexible_date("not-a-date")


def test_impossible_calendar_date_raises():
    with pytest.raises(ValueError):
        parse_flexible_date("2/30/2026")  # Feb 30th doesn't exist
