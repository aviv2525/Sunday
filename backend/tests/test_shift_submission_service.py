"""Tests for the weekly shift submission service, against isolated
Test*-prefixed tables (see tests/conftest.py).
"""
import io
import csv
from datetime import date, timedelta

import pytest

from services import shift_submission_service as svc

FUTURE_DATE = (date.today() + timedelta(days=7)).isoformat()
FUTURE_DATE_2 = (date.today() + timedelta(days=8)).isoformat()


def _csv_bytes(rows, columns=None):
    columns = columns or ["employee_id", "date", "shift_type", "available"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8")


def _row(employee_id, date_str=FUTURE_DATE, shift_type="Evening", available="true"):
    return {"employee_id": employee_id, "date": date_str, "shift_type": shift_type, "available": available}


@pytest.fixture
def seeded(employee_repo):
    for eid, name in [(9101, "Sub Employee One"), (9102, "Sub Employee Two"), (9103, "Sub Employee Three")]:
        employee_repo.create({
            "employee_id": eid, "full_name": name, "gender": "Female", "age": 28,
            "role": "employee", "branch_id": 1, "branch_city": "Tel Aviv",
            "tenure_months": 12, "status": "active",
        })
    return employee_repo


def _upload(seeded, file_bytes, submission_repo, batch_repo, **kwargs):
    return svc.upload_submissions(
        file_bytes, employee_repo=seeded, submission_repo=submission_repo, batch_repo=batch_repo, **kwargs
    )


# ---------------------------------------------------------------------------
# Valid upload
# ---------------------------------------------------------------------------

def test_valid_upload(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([_row(9101), _row(9102, available="false")])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)

    assert batch["status"] == "pending_review"
    assert batch["row_count"] == 2
    assert batch["rows_valid"] == 2
    assert batch["rows_invalid"] == 0
    assert batch["stored_count"] == 2
    assert batch["week"] == FUTURE_DATE


def test_missing_columns_rejected(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["employee_id", "date"])
    writer.writeheader()
    writer.writerow({"employee_id": 9101, "date": FUTURE_DATE})
    file_bytes = buf.getvalue().encode("utf-8")

    with pytest.raises(svc.ShiftSubmissionValidationError) as exc_info:
        _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert any("Missing required columns" in msg for msg in exc_info.value.errors)
    assert weekly_shift_submission_repo.list_all() == []


def test_unknown_employee_rejected(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([_row(999999)])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 0
    assert batch["rows_invalid"] == 1


def test_inactive_employee_rejected(seeded, weekly_shift_submission_repo, shift_submission_batch_repo, employee_repo):
    employee_repo.create({
        "employee_id": 9199, "full_name": "Inactive Sub", "gender": "Male", "age": 40,
        "role": "employee", "branch_id": 1, "branch_city": "Tel Aviv",
        "tenure_months": 12, "status": "inactive",
    })
    file_bytes = _csv_bytes([_row(9199)])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 0
    assert batch["rows_invalid"] == 1


def test_invalid_shift_type_rejected(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([_row(9101, shift_type="Night")])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 0
    assert batch["rows_invalid"] == 1


def test_date_within_max_past_days_accepted(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    # Within the default 30-day window (e.g. yesterday) -- accepted, since
    # historical operational data is still being imported after the fact.
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    file_bytes = _csv_bytes([_row(9101, date_str=yesterday)])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 1
    assert batch["rows_invalid"] == 0


def test_date_older_than_max_past_days_rejected(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    too_old = (date.today() - timedelta(days=svc.SHIFT_REQUEST_MAX_PAST_DAYS + 1)).isoformat()
    file_bytes = _csv_bytes([_row(9101, date_str=too_old)])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 0
    assert batch["rows_invalid"] == 1
    assert "days in the past" in batch["invalid_rows"][0]["errors"][0]


def test_max_past_days_is_configurable(monkeypatch, seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    monkeypatch.setattr(svc, "SHIFT_REQUEST_MAX_PAST_DAYS", 5)
    six_days_ago = (date.today() - timedelta(days=6)).isoformat()
    file_bytes = _csv_bytes([_row(9101, date_str=six_days_ago)])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 0
    assert batch["rows_invalid"] == 1


# ---------------------------------------------------------------------------
# US-style (M/D/YYYY) date fallback -- a common Excel re-save artifact
# ---------------------------------------------------------------------------

def test_us_style_date_with_unambiguous_day_accepted(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    # "7/21/YYYY" -- 21 can't be a month, so M/D/YYYY is the only valid reading.
    future_year = date.today().year + 1
    file_bytes = _csv_bytes([_row(9101, date_str=f"7/21/{future_year}")])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 1
    assert batch["rows_invalid"] == 0
    stored = weekly_shift_submission_repo.list_all()
    assert stored[0]["date"] == f"{future_year}-07-21"  # normalized to ISO, not stored as typed


def test_both_parts_valid_month_date_defaults_to_month_first(
    seeded, weekly_shift_submission_repo, shift_submission_batch_repo,
):
    # "7/9/YYYY" could be July 9th or September 7th, but every slash-date
    # this project produces is Excel's M/D/YYYY -- resolves as July 9th.
    future_year = date.today().year + 1
    file_bytes = _csv_bytes([_row(9101, date_str=f"7/9/{future_year}")])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 1
    assert batch["rows_invalid"] == 0
    stored = weekly_shift_submission_repo.list_all()
    assert stored[0]["date"] == f"{future_year}-07-09"


def test_unambiguous_day_first_slash_date_accepted(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    # "21/7/YYYY" -- 21 can't be a month, but IS a valid day, so this is
    # unambiguously D/M/YYYY (July 21st), not rejected.
    future_year = date.today().year + 1
    file_bytes = _csv_bytes([_row(9101, date_str=f"21/7/{future_year}")])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 1
    assert batch["rows_invalid"] == 0
    stored = weekly_shift_submission_repo.list_all()
    assert stored[0]["date"] == f"{future_year}-07-21"


def test_both_parts_invalid_as_month_slash_date_rejected(
    seeded, weekly_shift_submission_repo, shift_submission_batch_repo,
):
    # "21/25/YYYY" -- neither 21 nor 25 can be a month; genuinely invalid.
    future_year = date.today().year + 1
    file_bytes = _csv_bytes([_row(9101, date_str=f"21/25/{future_year}")])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 0
    assert batch["rows_invalid"] == 1


def test_malformed_row_rejected(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([_row("not-a-number")])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 0
    assert batch["rows_invalid"] == 1


def test_duplicate_within_file_detected(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([_row(9101), _row(9101)])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert batch["rows_valid"] == 1
    assert batch["duplicates_in_file"] == 1


def test_duplicate_whole_file_upload_rejected(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([_row(9101)])
    _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)

    with pytest.raises(svc.ShiftSubmissionDuplicateBatchError):
        _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)


# ---------------------------------------------------------------------------
# Review data
# ---------------------------------------------------------------------------

def test_missing_employees_reported(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([_row(9101)])  # 9102, 9103 never submit
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)

    assert batch["total_employees_submitted"] == 1
    assert batch["missing_employees_count"] == 2
    missing_ids = {m["employee_id"] for m in batch["missing_employees"]}
    assert missing_ids == {9102, 9103}


def test_availability_summary(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([
        _row(9101, available="true"), _row(9102, available="true"), _row(9103, available="false"),
    ])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)

    key = f"{FUTURE_DATE} Evening"
    assert batch["availability_summary"][key]["available"] == 2
    assert batch["availability_summary"][key]["unavailable"] == 1


def test_stores_only_valid_rows(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([_row(9101), _row(999999)])
    _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)

    stored = weekly_shift_submission_repo.list_all()
    assert len(stored) == 1
    assert stored[0]["employee_id"] == 9101


# ---------------------------------------------------------------------------
# Confirm workflow
# ---------------------------------------------------------------------------

def test_confirm_batch(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([_row(9101)])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)

    confirmed = svc.confirm_batch(batch["batch_id"], batch_repo=shift_submission_batch_repo)
    assert confirmed["status"] == "confirmed"


def test_confirm_unknown_batch_raises(shift_submission_batch_repo):
    with pytest.raises(svc.ShiftSubmissionNotFoundError):
        svc.confirm_batch("does-not-exist", batch_repo=shift_submission_batch_repo)


def test_confirm_twice_raises_conflict(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([_row(9101)])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)
    svc.confirm_batch(batch["batch_id"], batch_repo=shift_submission_batch_repo)

    with pytest.raises(svc.ShiftSubmissionConflictError):
        svc.confirm_batch(batch["batch_id"], batch_repo=shift_submission_batch_repo)


def test_get_batch(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    file_bytes = _csv_bytes([_row(9101)])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)

    fetched = svc.get_batch(batch["batch_id"], batch_repo=shift_submission_batch_repo)
    assert fetched["batch_id"] == batch["batch_id"]


def test_get_unknown_batch_raises(shift_submission_batch_repo):
    with pytest.raises(svc.ShiftSubmissionNotFoundError):
        svc.get_batch("does-not-exist", batch_repo=shift_submission_batch_repo)


def test_list_batches(seeded, weekly_shift_submission_repo, shift_submission_batch_repo):
    _upload(seeded, _csv_bytes([_row(9101)]), weekly_shift_submission_repo, shift_submission_batch_repo)
    _upload(seeded, _csv_bytes([_row(9101, date_str=FUTURE_DATE_2)]), weekly_shift_submission_repo, shift_submission_batch_repo)

    batches = svc.list_batches(
        batch_repo=shift_submission_batch_repo,
        submission_repo=weekly_shift_submission_repo,
        employee_repo=seeded,
    )
    assert len(batches) == 2


def test_list_batches_includes_branch_breakdown_and_request_count(
    seeded, weekly_shift_submission_repo, shift_submission_batch_repo, employee_repo,
):
    employee_repo.create({
        "employee_id": 9201, "full_name": "Sub Employee Branch2", "gender": "Female", "age": 30,
        "role": "employee", "branch_id": 2, "branch_city": "Ramat Gan",
        "tenure_months": 12, "status": "active",
    })
    file_bytes = _csv_bytes([_row(9101), _row(9102), _row(9201)])
    batch = _upload(seeded, file_bytes, weekly_shift_submission_repo, shift_submission_batch_repo)

    batches = svc.list_batches(
        batch_repo=shift_submission_batch_repo,
        submission_repo=weekly_shift_submission_repo,
        employee_repo=employee_repo,
    )
    listed = next(b for b in batches if b["batch_id"] == batch["batch_id"])

    assert listed["request_count"] == 3
    breakdown = {b["branch_id"]: b["employee_count"] for b in listed["branch_breakdown"]}
    assert breakdown == {1: 2, 2: 1}


# ---------------------------------------------------------------------------
# Cross-batch storage (regression: an older batch must never block a newer
# one from storing its own answer for the same employee/date/shift)
# ---------------------------------------------------------------------------

def test_same_slot_in_a_later_batch_is_stored_not_silently_dropped(
    seeded, weekly_shift_submission_repo, shift_submission_batch_repo,
):
    first_file = _csv_bytes([_row(9101)])
    first_batch = _upload(seeded, first_file, weekly_shift_submission_repo, shift_submission_batch_repo)
    assert first_batch["stored_count"] == 1

    # Different file (different bytes -> different batch), but employee
    # 9101's row is for the exact same date+shift as the first upload.
    second_file = _csv_bytes([_row(9101), _row(9102)])
    second_batch = _upload(seeded, second_file, weekly_shift_submission_repo, shift_submission_batch_repo)

    assert second_batch["stored_count"] == 2
    assert second_batch["duplicates_already_stored"] == 0

    rows_for_9101_in_second_batch = [
        r for r in weekly_shift_submission_repo.get_for_employee(9101)
        if r["batch_id"] == second_batch["batch_id"]
    ]
    assert len(rows_for_9101_in_second_batch) == 1
