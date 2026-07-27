"""Tests for the weekly completed-shift import service, against isolated
Test*-prefixed tables (see tests/conftest.py). Never touches the real
Employees/DigitalTwins/ShiftPerformance/ImportBatches/ScoringConfig data.
"""
import io
import csv

import pytest

from services import weekly_performance_service as svc

EMPLOYEE_ID = 7001
OTHER_EMPLOYEE_ID = 7002

FULL_SCORING_CONFIG = {
    "categories": {
        "sales_readiness": 0.18, "customer_service": 0.16, "reliability": 0.18,
        "teamwork": 0.14, "initiative": 0.12, "availability": 0.10,
        "retention_intent": 0.07, "physical_readiness": 0.05,
    },
}

BASE_TWIN = {
    "sales_readiness_score": 60.0, "customer_service_score": 60.0,
    "reliability_score": 60.0, "teamwork_score": 60.0, "initiative_score": 60.0,
    "availability_score": 60.0, "retention_intent_score": 60.0, "physical_readiness_score": 60.0,
    "overall_twin_score": 60.0, "profile_confidence": 0.35, "completed_shifts_total": 0,
    "twin_version": 1,
}


def _csv_bytes(rows, columns=None):
    columns = columns or [
        "shift_id", "employee_id", "branch_id", "date", "shift_type",
        "hours_worked", "total_sales_ils", "gross_profit_ils", "cash_issue",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8")


def _row(shift_id, employee_id=EMPLOYEE_ID, branch_id=1, date="2026-07-06",
         shift_type="Morning", hours_worked=8, total_sales_ils=800, gross_profit_ils=500, cash_issue=""):
    return {
        "shift_id": shift_id, "employee_id": employee_id, "branch_id": branch_id,
        "date": date, "shift_type": shift_type, "hours_worked": hours_worked,
        "total_sales_ils": total_sales_ils, "gross_profit_ils": gross_profit_ils,
        "cash_issue": cash_issue,
    }


@pytest.fixture
def seeded(employee_repo, digital_twin_repo, scoring_config_repo):
    employee_repo.create({
        "employee_id": EMPLOYEE_ID, "full_name": "Weekly Test Employee",
        "gender": "Male", "age": 30, "role": "employee",
        "branch_id": 1, "branch_city": "Tel Aviv", "tenure_months": 6, "status": "active",
    })
    employee_repo.create({
        "employee_id": OTHER_EMPLOYEE_ID, "full_name": "Weekly Test Employee Two",
        "gender": "Female", "age": 28, "role": "employee",
        "branch_id": 1, "branch_city": "Tel Aviv", "tenure_months": 3, "status": "active",
    })
    digital_twin_repo.create({"employee_id": EMPLOYEE_ID, **BASE_TWIN})
    digital_twin_repo.create({"employee_id": OTHER_EMPLOYEE_ID, **BASE_TWIN})
    scoring_config_repo.create_initial(FULL_SCORING_CONFIG)
    return {
        "employee_repo": employee_repo,
        "digital_twin_repo": digital_twin_repo,
        "scoring_config_repo": scoring_config_repo,
    }


def _import(repos, file_bytes, shift_performance_repo, import_batch_repo):
    return svc.import_weekly_performance(
        file_bytes,
        employee_repo=repos["employee_repo"],
        shift_performance_repo=shift_performance_repo,
        digital_twin_repo=repos["digital_twin_repo"],
        scoring_config_repo=repos["scoring_config_repo"],
        import_batch_repo=import_batch_repo,
    )


# ---------------------------------------------------------------------------
# Valid import
# ---------------------------------------------------------------------------

def test_valid_weekly_import(seeded, shift_performance_repo, import_batch_repo):
    file_bytes = _csv_bytes([_row(9001), _row(9002, employee_id=OTHER_EMPLOYEE_ID)])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert result["status"] == "completed"
    assert result["rows_received"] == 2
    assert result["rows_processed"] == 2
    assert result["rows_rejected"] == 0
    assert result["employees_affected"] == 2
    assert result["twins_updated"] == 2
    assert result["duplicates_skipped"] == 0
    assert result["errors"] == []


def test_missing_columns_rejected_before_any_write(seeded, shift_performance_repo, import_batch_repo):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["shift_id", "employee_id"])
    writer.writeheader()
    writer.writerow({"shift_id": 1, "employee_id": EMPLOYEE_ID})
    file_bytes = buf.getvalue().encode("utf-8")

    with pytest.raises(svc.WeeklyPerformanceValidationError) as exc_info:
        _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)
    assert any("Missing required columns" in msg for msg in exc_info.value.errors)

    assert shift_performance_repo.get_for_employee(EMPLOYEE_ID) == []
    assert import_batch_repo.get(__import__("hashlib").sha256(file_bytes).hexdigest()) is None


def test_invalid_data_types_reported_as_row_errors(seeded, shift_performance_repo, import_batch_repo):
    file_bytes = _csv_bytes([
        _row(9001),
        _row(9003, hours_worked="not-a-number"),
    ])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert result["rows_processed"] == 1
    assert result["rows_rejected"] == 1
    assert any("hours_worked" in str(e) for e in result["errors"])


def test_unknown_employee_rejected_not_created(seeded, shift_performance_repo, import_batch_repo, employee_repo):
    file_bytes = _csv_bytes([_row(9001, employee_id=999999)])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert result["rows_processed"] == 0
    assert result["rows_rejected"] == 1
    assert any("unknown employee_id" in str(e) for e in result["errors"])
    assert employee_repo.get(999999) is None


def test_invalid_hours_rejected(seeded, shift_performance_repo, import_batch_repo):
    file_bytes = _csv_bytes([_row(9001, hours_worked=-2), _row(9002, hours_worked=0), _row(9003, hours_worked=25)])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)
    assert result["rows_processed"] == 0
    assert result["rows_rejected"] == 3


def test_profit_exceeding_sales_rejected(seeded, shift_performance_repo, import_batch_repo):
    file_bytes = _csv_bytes([_row(9001, total_sales_ils=100, gross_profit_ils=200)])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)
    assert result["rows_processed"] == 0
    assert result["rows_rejected"] == 1


def test_future_date_rejected(seeded, shift_performance_repo, import_batch_repo):
    file_bytes = _csv_bytes([_row(9001, date="2099-01-01")])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)
    assert result["rows_processed"] == 0
    assert result["rows_rejected"] == 1


# ---------------------------------------------------------------------------
# US-style (M/D/YYYY) date fallback -- shared with shift_submission_service
# (utils/flexible_date.py), a common Excel re-save artifact
# ---------------------------------------------------------------------------

def test_us_style_date_with_unambiguous_day_accepted_and_normalized(
    seeded, shift_performance_repo, import_batch_repo,
):
    # "7/13/2026" -- 13 can't be a month, so M/D/YYYY is the only valid reading.
    file_bytes = _csv_bytes([_row(9001, date="7/13/2026")])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert result["rows_processed"] == 1
    assert result["rows_rejected"] == 0
    stored = shift_performance_repo.get_for_employee(EMPLOYEE_ID)
    assert stored[0]["date"] == "2026-07-13"  # normalized to ISO, not stored as typed


def test_both_parts_valid_month_date_defaults_to_month_first(seeded, shift_performance_repo, import_batch_repo):
    # "7/6/2026" could be July 6th or June 7th, but every slash-date this
    # project produces is Excel's M/D/YYYY -- resolves as July 6th.
    file_bytes = _csv_bytes([_row(9001, date="7/6/2026")])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert result["rows_processed"] == 1
    assert result["rows_rejected"] == 0
    stored = shift_performance_repo.get_for_employee(EMPLOYEE_ID)
    assert stored[0]["date"] == "2026-07-06"


def test_unambiguous_day_first_slash_date_accepted(seeded, shift_performance_repo, import_batch_repo):
    # "13/7/2026" -- 13 can't be a month, but IS a valid day, so this is
    # unambiguously D/M/YYYY (July 13th), not rejected.
    file_bytes = _csv_bytes([_row(9001, date="13/7/2026")])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert result["rows_processed"] == 1
    assert result["rows_rejected"] == 0
    stored = shift_performance_repo.get_for_employee(EMPLOYEE_ID)
    assert stored[0]["date"] == "2026-07-13"


def test_both_parts_invalid_as_month_slash_date_rejected(seeded, shift_performance_repo, import_batch_repo):
    # "21/25/2026" -- neither 21 nor 25 can be a month; genuinely invalid.
    file_bytes = _csv_bytes([_row(9001, date="21/25/2026")])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert result["rows_processed"] == 0
    assert result["rows_rejected"] == 1


def test_us_style_future_date_still_rejected_as_future(seeded, shift_performance_repo, import_batch_repo):
    # Parsing succeeds (unambiguous), but the future-date business rule
    # still applies on top of it -- the two checks are independent.
    file_bytes = _csv_bytes([_row(9001, date="12/31/2099")])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert result["rows_processed"] == 0
    assert result["rows_rejected"] == 1
    assert any("in the future" in str(e) for e in result["errors"])


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------

def test_duplicate_shift_record_within_file_skipped(seeded, shift_performance_repo, import_batch_repo):
    file_bytes = _csv_bytes([_row(9001), _row(9001)])  # exact duplicate row
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)
    assert result["rows_processed"] == 1
    assert result["duplicates_skipped"] == 1


def test_duplicate_shift_record_against_already_stored(seeded, shift_performance_repo, import_batch_repo):
    _import(seeded, _csv_bytes([_row(9001)]), shift_performance_repo, import_batch_repo)

    second_file = _csv_bytes([_row(9001), _row(9002)])  # 9001 already stored, 9002 new
    result = _import(seeded, second_file, shift_performance_repo, import_batch_repo)
    assert result["rows_processed"] == 1
    assert result["duplicates_skipped"] == 1


def test_duplicate_entire_upload_returns_conflict_without_reprocessing(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    file_bytes = _csv_bytes([_row(9001)])
    _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)
    twin_after_first = digital_twin_repo.get(EMPLOYEE_ID)

    with pytest.raises(svc.WeeklyPerformanceDuplicateBatchError):
        _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    # twin must not have been touched a second time
    twin_after_second_attempt = digital_twin_repo.get(EMPLOYEE_ID)
    assert twin_after_second_attempt["twin_version"] == twin_after_first["twin_version"]


# ---------------------------------------------------------------------------
# Digital Twin recalculation
# ---------------------------------------------------------------------------

def test_evidence_backed_categories_change(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    file_bytes = _csv_bytes([_row(9001, hours_worked=9, total_sales_ils=1800, gross_profit_ils=1260, cash_issue="false")])
    _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    twin = digital_twin_repo.get(EMPLOYEE_ID)
    # high performance shift should nudge these categories up from the 60 baseline
    assert twin["sales_readiness_score"] != 60.0
    assert twin["customer_service_score"] != 60.0
    assert twin["reliability_score"] != 60.0
    assert twin["physical_readiness_score"] != 60.0


def test_categories_without_evidence_remain_unchanged(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    file_bytes = _csv_bytes([_row(9001)])
    _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    twin = digital_twin_repo.get(EMPLOYEE_ID)
    assert twin["teamwork_score"] == 60.0
    assert twin["initiative_score"] == 60.0
    assert twin["availability_score"] == 60.0
    assert twin["retention_intent_score"] == 60.0


def test_baseline_preserved_across_two_recalculations(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    _import(seeded, _csv_bytes([_row(9001, total_sales_ils=1800, gross_profit_ils=1260, hours_worked=9)]),
            shift_performance_repo, import_batch_repo)
    twin_after_first = digital_twin_repo.get(EMPLOYEE_ID)
    assert twin_after_first["baseline_sales_readiness_score"] == 60.0

    _import(seeded, _csv_bytes([_row(9002, total_sales_ils=0, gross_profit_ils=0)]),
            shift_performance_repo, import_batch_repo)
    twin_after_second = digital_twin_repo.get(EMPLOYEE_ID)
    # baseline must not have drifted after the second recalculation
    assert twin_after_second["baseline_sales_readiness_score"] == 60.0


# ---------------------------------------------------------------------------
# Confidence, completed shifts, twin_version, overall score
# ---------------------------------------------------------------------------

def test_confidence_increases_after_import(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    file_bytes = _csv_bytes([_row(9001)])
    _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)
    twin = digital_twin_repo.get(EMPLOYEE_ID)
    assert twin["profile_confidence"] > 0.35


def test_confidence_caps_at_095(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    # Simulate confidence growing across many realistic weekly imports (a
    # few shifts per employee per file, like real weekly volume) rather
    # than one huge file -- a single employee having >99 shifts in one
    # import would exceed DynamoDB's 100-item TransactWriteItems cap,
    # which is a documented, realistic-volume-only boundary (see report).
    for week in range(20):
        rows = [_row(9000 + week * 10 + i, date="2026-07-06") for i in range(6)]
        _import(seeded, _csv_bytes(rows), shift_performance_repo, import_batch_repo)

    twin = digital_twin_repo.get(EMPLOYEE_ID)
    assert twin["completed_shifts_total"] == 120
    assert twin["profile_confidence"] == 0.95


def test_completed_shifts_total_increments_by_rows_processed(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    file_bytes = _csv_bytes([_row(9001), _row(9002)])
    _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)
    twin = digital_twin_repo.get(EMPLOYEE_ID)
    assert twin["completed_shifts_total"] == 2


def test_twin_version_increments_exactly_once_per_import(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    file_bytes = _csv_bytes([_row(9001), _row(9002), _row(9003)])  # 3 shifts, same employee
    _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)
    twin = digital_twin_repo.get(EMPLOYEE_ID)
    assert twin["twin_version"] == 2  # started at 1, one recalculation event


def test_overall_score_uses_scoring_config_weights(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    file_bytes = _csv_bytes([_row(9001, total_sales_ils=1800, gross_profit_ils=1260, hours_worked=9)])
    _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)
    twin = digital_twin_repo.get(EMPLOYEE_ID)

    weights = FULL_SCORING_CONFIG["categories"]
    expected = round(sum(twin[f"{cat}_score"] * w for cat, w in weights.items()), 2)
    assert twin["overall_twin_score"] == expected


def test_persistence_after_refetch(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    file_bytes = _csv_bytes([_row(9001)])
    _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    first_fetch = digital_twin_repo.get(EMPLOYEE_ID)
    second_fetch = digital_twin_repo.get(EMPLOYEE_ID)
    assert first_fetch == second_fetch

    stored_shifts = shift_performance_repo.get_for_employee(EMPLOYEE_ID)
    assert len(stored_shifts) == 1
    assert stored_shifts[0]["shift_id"] == 9001


def test_no_partial_changes_after_row_validation_failure(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    """A file with one bad row for an employee shouldn't write that
    employee's good rows in isolation from a twin update -- the whole
    per-employee transaction either fully applies or doesn't.
    """
    file_bytes = _csv_bytes([_row(9001), _row(9002, hours_worked=-5)])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert result["rows_processed"] == 1  # 9001 still succeeds independently
    assert result["rows_rejected"] == 1   # 9002 rejected at validation, never attempted

    stored = shift_performance_repo.get_for_employee(EMPLOYEE_ID)
    assert [s["shift_id"] for s in stored] == [9001]

    twin = digital_twin_repo.get(EMPLOYEE_ID)
    assert twin["twin_version"] == 2  # exactly one recalculation, from the one valid row


def test_uses_full_operational_history_not_only_latest_week(seeded, shift_performance_repo, import_batch_repo, digital_twin_repo):
    _import(seeded, _csv_bytes([_row(9001, total_sales_ils=1800, gross_profit_ils=1260, hours_worked=9)]),
            shift_performance_repo, import_batch_repo)
    twin_after_week1 = digital_twin_repo.get(EMPLOYEE_ID)

    _import(seeded, _csv_bytes([_row(9002, date="2026-07-13", total_sales_ils=1800, gross_profit_ils=1260, hours_worked=9)]),
            shift_performance_repo, import_batch_repo)
    twin_after_week2 = digital_twin_repo.get(EMPLOYEE_ID)

    # with more consistent high-performance history, operational weight and
    # score should have moved further from the baseline after week 2
    assert twin_after_week2["completed_shifts_total"] == 2
    assert twin_after_week2["sales_readiness_score"] >= twin_after_week1["sales_readiness_score"]


# ---------------------------------------------------------------------------
# Dev-tooling response fields: affected_employee_ids / twin_update_summary
# ---------------------------------------------------------------------------

def test_affected_employee_ids_returned(seeded, shift_performance_repo, import_batch_repo):
    file_bytes = _csv_bytes([_row(9001), _row(9002, employee_id=OTHER_EMPLOYEE_ID)])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert sorted(result["affected_employee_ids"]) == sorted([EMPLOYEE_ID, OTHER_EMPLOYEE_ID])


def test_twin_update_summary_returned_with_before_after(seeded, shift_performance_repo, import_batch_repo):
    file_bytes = _csv_bytes([_row(9001)])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert len(result["twin_update_summary"]) == 1
    entry = result["twin_update_summary"][0]
    assert entry["employee_id"] == EMPLOYEE_ID

    expected_fields = {
        "sales_readiness_score", "reliability_score", "customer_service_score",
        "overall_twin_score", "profile_confidence",
    }
    assert set(entry["before"].keys()) == expected_fields
    assert set(entry["after"].keys()) == expected_fields

    # This is the employee's first-ever recalculation, so "before" must
    # exactly match the seeded pre-import twin, and "after" must have moved
    # (evidence-backed categories are never a no-op on the very first import).
    assert entry["before"] == {
        "sales_readiness_score": 60.0, "reliability_score": 60.0,
        "customer_service_score": 60.0, "overall_twin_score": 60.0,
        "profile_confidence": 0.35,
    }
    assert entry["after"]["sales_readiness_score"] != entry["before"]["sales_readiness_score"]


def test_rejected_row_employee_not_in_affected_ids_or_summary(seeded, shift_performance_repo, import_batch_repo):
    file_bytes = _csv_bytes([_row(9001), _row(9002, employee_id=OTHER_EMPLOYEE_ID, hours_worked=-2)])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert result["affected_employee_ids"] == [EMPLOYEE_ID]
    assert [e["employee_id"] for e in result["twin_update_summary"]] == [EMPLOYEE_ID]


def test_employee_without_twin_not_in_affected_ids_or_summary(
    seeded, shift_performance_repo, import_batch_repo, employee_repo,
):
    # A valid row (real, active employee) but that employee has no Digital
    # Twin -- an employee-level failure, distinct from a row-level one.
    no_twin_id = 7003
    employee_repo.create({
        "employee_id": no_twin_id, "full_name": "No Twin Employee", "gender": "Male",
        "age": 30, "role": "employee", "branch_id": 1, "branch_city": "Tel Aviv",
        "tenure_months": 1, "status": "active",
    })
    file_bytes = _csv_bytes([_row(9001), _row(9002, employee_id=no_twin_id)])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    assert result["affected_employee_ids"] == [EMPLOYEE_ID]
    assert [e["employee_id"] for e in result["twin_update_summary"]] == [EMPLOYEE_ID]
    assert any(
        e.get("employee_id") == no_twin_id and "No Digital Twin exists" in str(e["errors"])
        for e in result["errors"]
    )


def test_existing_response_fields_unchanged(seeded, shift_performance_repo, import_batch_repo):
    """Regression guard: the new fields must be additive only -- every field
    the response had before this change must still be present with the same
    meaning."""
    file_bytes = _csv_bytes([_row(9001), _row(9002, employee_id=OTHER_EMPLOYEE_ID)])
    result = _import(seeded, file_bytes, shift_performance_repo, import_batch_repo)

    original_fields = {
        "status", "batch_id", "rows_received", "rows_processed", "rows_rejected",
        "employees_affected", "twins_updated", "chemistry_pairs_updated",
        "duplicates_skipped", "errors",
    }
    assert original_fields.issubset(result.keys())
    assert result["status"] == "completed"
    assert result["rows_received"] == 2
    assert result["rows_processed"] == 2
    assert result["rows_rejected"] == 0
    assert result["employees_affected"] == 2
    assert result["twins_updated"] == 2
    assert result["duplicates_skipped"] == 0
    assert result["errors"] == []
    # New fields are additions, not replacements of anything above.
    assert "affected_employee_ids" in result
    assert "twin_update_summary" in result
