"""Shared flexible date parsing for CSV imports (Shift Requests, Weekly
Performance). Extracted from services/shift_submission_service.py so both
importers -- which independently hit the exact same Excel-re-save artifact --
share one implementation instead of two copies drifting apart.
"""
import re
from datetime import date

# Matches a slash-separated numeric date with no way to tell month/day apart
# by field count alone (e.g. "7/21/2026" or "2/8/2026"). Different source
# files have used both M/D/YYYY (US-locale Excel re-saves) and D/M/YYYY
# (day-first exports) -- there is no single project-wide convention, so the
# format alone can't tell you which this row is.
_SLASH_DATE_PATTERN = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def _candidate_dates(year, first, second):
    """Every structurally-valid calendar date obtainable by reading
    (first, second) as (month, day) and/or (day, month). Usually one
    reading is invalid (e.g. "21" can't be a month) leaving a single
    candidate; when both parts are <= 12, both readings are structurally
    valid and it's genuinely ambiguous from the numbers alone.
    """
    candidates = []
    try:
        candidates.append(date(year, first, second))  # M/D/YYYY
    except ValueError:
        pass
    if second != first:
        try:
            candidates.append(date(year, second, first))  # D/M/YYYY
        except ValueError:
            pass
    return candidates


def parse_flexible_date(raw_date, is_plausible=None, reference_date=None):
    """Parses a CSV date cell. Accepts ISO format (YYYY-MM-DD, the documented
    format) and, as a fallback, a slash-separated date (e.g. 7/21/2026 or
    2/8/2026) in either M/D/YYYY or D/M/YYYY order.

    When the slash form is structurally unambiguous (one reading is not a
    real calendar date -- e.g. "7/21" can only be M/D, "21" isn't a month),
    that reading is used directly.

    When BOTH readings are structurally valid (both parts <= 12, e.g.
    "2/8/2026"), the format alone can't disambiguate -- this project has
    seen files in both conventions. Two optional hints resolve it, in order:

    1. `is_plausible(date) -> bool` -- typically "is this within the
       accepted recent-past/future window for what's being imported." If
       exactly one reading passes, that one is used -- e.g. for a Shift
       Requests file uploaded in late July, "2/8/2026" read as August 2nd
       is plausible (near future) while read as February 8th is not (6
       months stale), so August 2nd wins without guessing blindly.
    2. `reference_date` (typically today) -- if `is_plausible` didn't
       narrow it to one (e.g. "7/8/2026" where both July 8th, 18 days ago,
       and August 7th, 12 days away, pass a wide 30-day window), whichever
       reading is closer to `reference_date` wins -- a Shift Request is
       almost always about the nearer date, not the further one.

    If neither hint narrows it down (or neither is given), this falls back
    to M/D/YYYY as a documented default.
    """
    try:
        return date.fromisoformat(raw_date)
    except ValueError:
        pass

    match = _SLASH_DATE_PATTERN.match(raw_date)
    if not match:
        raise ValueError(f"date {raw_date!r} is not a valid ISO date (YYYY-MM-DD)")

    first, second, year = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    candidates = _candidate_dates(year, first, second)

    if not candidates:
        raise ValueError(f"date {raw_date!r} is not a valid ISO date (YYYY-MM-DD) or M/D/YYYY date")
    if len(candidates) == 1:
        return candidates[0]

    remaining = candidates
    if is_plausible is not None:
        plausible = [c for c in candidates if is_plausible(c)]
        if len(plausible) == 1:
            return plausible[0]
        if plausible:
            remaining = plausible

    if reference_date is not None:
        return min(remaining, key=lambda c: abs((c - reference_date).days))

    return remaining[0]  # ambiguous either way -- default to M/D/YYYY
