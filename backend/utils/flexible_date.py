"""Shared flexible date parsing for CSV imports (Shift Requests, Weekly
Performance). Extracted from services/shift_submission_service.py so both
importers -- which independently hit the exact same Excel-re-save artifact --
share one implementation instead of two copies drifting apart.
"""
import re
from datetime import date

# Matches a slash-separated numeric date with no way to tell month/day apart
# by field count alone (e.g. "7/21/2026"). Excel commonly rewrites an
# ISO-format date column to this locale style when a CSV is re-saved.
_SLASH_DATE_PATTERN = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def parse_flexible_date(raw_date):
    """Parses a CSV date cell. Accepts ISO format (YYYY-MM-DD, the documented
    format) and, as a fallback, US-style M/D/YYYY (e.g. 7/21/2026) -- a
    common artifact of a CSV being re-saved from Excel.

    Every slash-formatted date this project has actually encountered (Shift
    Requests and Weekly Performance imports both) has been Excel's US-locale
    M/D/YYYY rewrite -- never D/M/YYYY -- so when both parts could in theory
    be either a month or a day (e.g. "7/6/2026"), we resolve it as M/D/YYYY
    rather than rejecting it: confirmed with the project owner that all
    source data for this system is produced the same way, so there is no
    real ambiguity in practice. A first part that can't be a month at all
    (> 12) still fails, since that's not a shape this pipeline produces.
    """
    try:
        return date.fromisoformat(raw_date)
    except ValueError:
        pass

    match = _SLASH_DATE_PATTERN.match(raw_date)
    if not match:
        raise ValueError(f"date {raw_date!r} is not a valid ISO date (YYYY-MM-DD)")

    month, day, year = (int(match.group(1)), int(match.group(2)), int(match.group(3)))

    if month > 12:
        raise ValueError(f"date {raw_date!r} is not a valid ISO date (YYYY-MM-DD) or M/D/YYYY date")

    try:
        return date(year, month, day)
    except ValueError as exc:
        raise ValueError(f"date {raw_date!r} is not a valid date: {exc}") from exc
