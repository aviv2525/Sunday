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


def test_unambiguous_day_first_date_parsed():
    # "13/7/2026" -- 13 can't be a month, but IS a valid day, so this is
    # unambiguously D/M/YYYY (July 13th), not rejected outright.
    assert parse_flexible_date("13/7/2026") == date(2026, 7, 13)


def test_garbage_string_raises():
    with pytest.raises(ValueError, match="not a valid ISO date"):
        parse_flexible_date("not-a-date")


def test_both_parts_invalid_as_month_raises():
    with pytest.raises(ValueError, match="not a valid ISO date"):
        parse_flexible_date("13/14/2026")


def test_impossible_calendar_date_raises():
    with pytest.raises(ValueError):
        parse_flexible_date("2/30/2026")  # Feb 30th doesn't exist, and 30 isn't a month either


# ---------------------------------------------------------------------------
# Ambiguous dates resolved via plausibility (the real-world bug: a Shift
# Requests file used D/M/YYYY -- "2/8/2026" meaning August 2nd -- and the
# old "always assume M/D/YYYY" default silently misread it as February 8th)
# ---------------------------------------------------------------------------

def test_ambiguous_date_resolved_to_the_one_plausible_reading():
    # "2/8/2026": Feb 8th (M/D) vs Aug 2nd (D/M). Only August is plausible here.
    result = parse_flexible_date("2/8/2026", is_plausible=lambda d: d.month == 8)
    assert result == date(2026, 8, 2)


def test_ambiguous_date_falls_back_to_month_first_when_both_plausible():
    result = parse_flexible_date("7/6/2026", is_plausible=lambda d: True)
    assert result == date(2026, 7, 6)


def test_ambiguous_date_falls_back_to_month_first_when_neither_plausible():
    result = parse_flexible_date("7/6/2026", is_plausible=lambda d: False)
    assert result == date(2026, 7, 6)


def test_ambiguous_date_with_no_plausibility_check_defaults_to_month_first():
    assert parse_flexible_date("7/6/2026") == date(2026, 7, 6)


def test_ambiguous_date_uses_reference_date_when_both_readings_are_plausible():
    # "7/8/2026": July 8th (M/D, 18 days before the reference date) vs
    # August 7th (D/M, 12 days after). Both pass a wide plausibility
    # window, so the closer-to-reference reading (August 7th) wins.
    result = parse_flexible_date(
        "7/8/2026", is_plausible=lambda d: True, reference_date=date(2026, 7, 26),
    )
    assert result == date(2026, 8, 7)


def test_ambiguous_date_reference_date_used_without_plausibility_check():
    result = parse_flexible_date("7/8/2026", reference_date=date(2026, 7, 26))
    assert result == date(2026, 8, 7)
