"""Tests for the Virtual Shift Simulation module (Step 13), against
isolated Test*-prefixed DynamoDB tables (see tests/conftest.py). Chemistry/
branch sales history (business_analysis_tools) is monkeypatched with
synthetic data, exactly as test_virtual_shift_service.py and
test_weekly_scheduling_service.py do.
"""
import csv
import io
from datetime import date, timedelta

import pandas as pd
import pytest

from repositories.exceptions import ItemNotFoundError
from services import virtual_shift_service as vs_module
from services import virtual_shift_simulation_service as svc
from services import weekly_scheduling_service as scheduling_svc


def _next_monday():
    today = date.today()
    days_ahead = (0 - today.weekday()) % 7
    days_ahead = days_ahead or 7
    return today + timedelta(days=days_ahead)


MONDAY = _next_monday()
TUESDAY = MONDAY + timedelta(days=1)
BRANCH_ID = 1
BRANCH_CITY = "Tel Aviv"

BASE_TWIN = {
    "sales_readiness_score": 70.0, "customer_service_score": 70.0,
    "reliability_score": 70.0, "teamwork_score": 70.0, "initiative_score": 70.0,
    "availability_score": 70.0, "retention_intent_score": 70.0, "physical_readiness_score": 70.0,
    "overall_twin_score": 70.0, "profile_confidence": 0.8, "completed_shifts_total": 10,
    "twin_version": 1,
}

CSV_COLUMNS = ["shift_id", "date", "weekday", "shift_type", "branch_id", "branch_city", "employee_id", "employee_name", "hours_worked"]


def _csv_bytes(rows):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8")


def _row(shift_id, emp_id, d=MONDAY, shift_type="Morning", hours=8, branch_id=BRANCH_ID, name=None):
    return {
        "shift_id": shift_id, "date": d.isoformat(), "weekday": d.strftime("%A"), "shift_type": shift_type,
        "branch_id": branch_id, "branch_city": BRANCH_CITY, "employee_id": emp_id,
        "employee_name": name or f"Employee {emp_id}", "hours_worked": hours,
    }


def _employees_df():
    return pd.DataFrame([{"employee_id": e, "full_name": f"Employee {e}", "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY} for e in [9301, 9302, 9303]])


def _branches_df():
    return pd.DataFrame([{"branch_id": BRANCH_ID, "city": BRANCH_CITY}])


@pytest.fixture
def operational_data(monkeypatch):
    def fake_load_data(data_dir=None):
        empty = pd.DataFrame(columns=["shift_id", "date", "weekday", "shift_type", "branch_id", "branch_city", "employee_id", "employee_name", "hours_worked"])
        return _employees_df(), _branches_df(), empty, pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    monkeypatch.setattr(vs_module.business_analysis_tools, "load_data", fake_load_data)
    return fake_load_data


@pytest.fixture
def repos(
    employee_repo, digital_twin_repo, weekly_shift_submission_repo, shift_submission_batch_repo,
    weekly_schedule_recommendation_repo, weekly_scheduling_cycle_repo, shift_simulation_repo,
    sequence_repo, operational_data,
):
    return {
        "employee_repo": employee_repo,
        "digital_twin_repo": digital_twin_repo,
        "submission_repo": weekly_shift_submission_repo,
        "batch_repo": shift_submission_batch_repo,
        "schedule_repo": weekly_schedule_recommendation_repo,
        "cycle_repo": weekly_scheduling_cycle_repo,
        "simulation_repo": shift_simulation_repo,
        "sequence_repo": sequence_repo,
    }


def _seed_employee(repos, employee_id, name=None, status="active", twin_overrides=None):
    repos["employee_repo"].create({
        "employee_id": employee_id, "full_name": name or f"Employee {employee_id}", "gender": "Female", "age": 28,
        "role": "employee", "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY,
        "tenure_months": 12, "status": status,
    })
    repos["digital_twin_repo"].create({"employee_id": employee_id, **BASE_TWIN, **(twin_overrides or {})})


def _run(repos, file_bytes=None, schedule_id=None, uploaded_by=None):
    return svc.run_simulation(
        file_bytes=file_bytes, schedule_id=schedule_id, uploaded_by=uploaded_by,
        employee_repo=repos["employee_repo"], digital_twin_repo=repos["digital_twin_repo"],
        submission_repo=repos["submission_repo"], batch_repo=repos["batch_repo"],
        schedule_repo=repos["schedule_repo"], cycle_repo=repos["cycle_repo"],
        simulation_repo=repos["simulation_repo"], sequence_repo=repos["sequence_repo"],
    )


# ---------------------------------------------------------------------------
# Structural / row validation
# ---------------------------------------------------------------------------

def test_missing_columns_rejected(repos):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["employee_id"])
    writer.writeheader()
    writer.writerow({"employee_id": 9301})
    with pytest.raises(svc.SimulationValidationError):
        _run(repos, file_bytes=buf.getvalue().encode("utf-8"))


def test_no_valid_rows_rejected(repos):
    _seed_employee(repos, 9301)
    rows = [_row(1, 9301, shift_type="INVALID")]
    with pytest.raises(svc.SimulationValidationError):
        _run(repos, file_bytes=_csv_bytes(rows))


def test_date_within_max_past_days_included(repos):
    # Within the default 30-day window (e.g. yesterday) -- included, since
    # historical operational data is still being imported after the fact.
    _seed_employee(repos, 9301)
    yesterday = date.today() - timedelta(days=1)
    rows = [_row(1, 9301, d=yesterday), _row(2, 9301, d=TUESDAY)]
    result = _run(repos, file_bytes=_csv_bytes(rows))
    assert result["rows_invalid"] == 0
    assert result["rows_valid"] == 2


def test_date_older_than_max_past_days_excluded(repos):
    _seed_employee(repos, 9301)
    too_old = date.today() - timedelta(days=svc.SIMULATION_MAX_PAST_DAYS + 1)
    rows = [_row(1, 9301, d=too_old), _row(2, 9301, d=TUESDAY)]
    result = _run(repos, file_bytes=_csv_bytes(rows))
    assert result["rows_invalid"] == 1
    assert result["rows_valid"] == 1
    assert "days in the past" in result["row_errors"][0]["errors"][0]


def test_simulation_max_past_days_is_configurable(monkeypatch, repos):
    monkeypatch.setattr(svc, "SIMULATION_MAX_PAST_DAYS", 5)
    _seed_employee(repos, 9301)
    six_days_ago = date.today() - timedelta(days=6)
    rows = [_row(1, 9301, d=six_days_ago), _row(2, 9301, d=TUESDAY)]
    result = _run(repos, file_bytes=_csv_bytes(rows))
    assert result["rows_invalid"] == 1
    assert result["rows_valid"] == 1


def test_invalid_shift_type_excluded(repos):
    _seed_employee(repos, 9301)
    rows = [_row(1, 9301, shift_type="Afternoon")]
    with pytest.raises(svc.SimulationValidationError):
        _run(repos, file_bytes=_csv_bytes(rows))


def test_invalid_hours_worked_excluded(repos):
    _seed_employee(repos, 9301)
    _seed_employee(repos, 9302)
    rows = [_row(1, 9301, hours=0), _row(2, 9302, d=TUESDAY, hours=8)]
    result = _run(repos, file_bytes=_csv_bytes(rows))
    assert result["rows_invalid"] == 1
    assert result["rows_valid"] == 1


def test_unknown_branch_id_excluded(repos):
    _seed_employee(repos, 9301)
    rows = [_row(1, 9301, branch_id=999)]
    with pytest.raises(svc.SimulationValidationError):
        _run(repos, file_bytes=_csv_bytes(rows))


def test_duplicate_employee_shift_excluded(repos):
    _seed_employee(repos, 9301)
    rows = [_row(1, 9301), _row(1, 9301)]
    result = _run(repos, file_bytes=_csv_bytes(rows))
    assert result["rows_invalid"] == 1
    assert result["rows_valid"] == 1


def test_overlapping_shifts_same_day_rejected(repos):
    _seed_employee(repos, 9301)
    _seed_employee(repos, 9302)
    rows = [
        _row(1, 9301, d=MONDAY, shift_type="Morning"), _row(2, 9301, d=MONDAY, shift_type="Evening"),
        _row(3, 9302, d=TUESDAY, shift_type="Morning"),  # keeps at least one valid row so the file isn't wholly rejected
    ]
    result = _run(repos, file_bytes=_csv_bytes(rows))
    assert result["rows_valid"] == 1
    assert result["rows_invalid"] == 1
    all_assigned = {e["employee_id"] for s in result["shifts"] for e in s["assigned_employees"]}
    assert 9301 not in all_assigned


def test_weekday_mismatch_is_a_warning_not_an_error(repos):
    _seed_employee(repos, 9301)
    row = _row(1, 9301, d=MONDAY)
    row["weekday"] = "Sunday"  # deliberately wrong
    result = _run(repos, file_bytes=_csv_bytes([row]))
    assert result["rows_valid"] == 1
    assert any("weekday" in w["message"] for w in result["warnings"])


def test_inactive_employee_is_a_warning_and_still_simulated(repos):
    _seed_employee(repos, 9301, status="inactive")
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301)]))
    assert result["rows_valid"] == 1
    assert any("inactive" in w["message"] for w in result["warnings"])
    assert result["shifts"][0]["assigned_count"] == 1


def test_unknown_employee_id_blocks_entire_simulation(repos):
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9999, name="Ghost Person")]))
    assert result["status"] == "needs_correction"
    assert len(result["unknown_employee_errors"]) == 1
    issue = result["unknown_employee_errors"][0]
    assert "does not exist" in issue["message"]
    assert "suggested_employee_id" not in issue
    assert "overall_simulation_score" not in result


def test_unknown_employee_with_similar_name_gets_suggestion(repos):
    _seed_employee(repos, 9301, name="Aviv")
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9998, name="Avivv")]))
    assert result["status"] == "needs_correction"
    issue = result["unknown_employee_errors"][0]
    assert issue["suggested_employee_id"] == 9301
    assert issue["suggested_full_name"] == "Aviv"
    assert issue["message"] == 'Employee "Avivv" was not found. Did you mean "Aviv"?'


def test_unknown_employee_with_no_close_match_has_no_suggestion(repos):
    _seed_employee(repos, 9301, name="Aviv")
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9998, name="Zzqxxxxxxx")]))
    issue = result["unknown_employee_errors"][0]
    assert "suggested_employee_id" not in issue


def test_apply_corrections_accept_all_suggestions_completes(repos):
    _seed_employee(repos, 9301, name="Aviv")
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9998, d=MONDAY, shift_type="Morning", name="Avivv")]))
    row_number = result["unknown_employee_errors"][0]["row"]

    resolved = svc.apply_corrections(
        result["simulation_id"], accept_all_suggestions=True,
        simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"],
        digital_twin_repo=repos["digital_twin_repo"], submission_repo=repos["submission_repo"], batch_repo=repos["batch_repo"],
    )
    assert resolved["status"] == "completed"
    assert resolved["applied_corrections"] == {str(row_number): 9301}
    assert resolved["shifts"][0]["assigned_employees"][0]["employee_id"] == 9301


def test_apply_corrections_manual_mapping_completes(repos):
    _seed_employee(repos, 9301, name="Aviv")
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9998, name="Someone Else")]))
    row_number = result["unknown_employee_errors"][0]["row"]

    resolved = svc.apply_corrections(
        result["simulation_id"], corrections={str(row_number): 9301},
        simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"],
        digital_twin_repo=repos["digital_twin_repo"], submission_repo=repos["submission_repo"], batch_repo=repos["batch_repo"],
    )
    assert resolved["status"] == "completed"


def test_apply_corrections_partial_stays_needs_correction(repos):
    _seed_employee(repos, 9301, name="Aviv")
    _seed_employee(repos, 9302, name="Noa")
    rows = [_row(1, 9998, d=MONDAY, name="Avivv"), _row(2, 9997, d=TUESDAY, name="Noaa")]
    result = _run(repos, file_bytes=_csv_bytes(rows))
    assert len(result["unknown_employee_errors"]) == 2
    first_row = result["unknown_employee_errors"][0]["row"]

    partial = svc.apply_corrections(
        result["simulation_id"], corrections={str(first_row): 9301},
        simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"],
        digital_twin_repo=repos["digital_twin_repo"], submission_repo=repos["submission_repo"], batch_repo=repos["batch_repo"],
    )
    assert partial["status"] == "needs_correction"
    assert partial["applied_corrections"] == {str(first_row): 9301}


def test_apply_corrections_invalid_replacement_employee_id_rejected(repos):
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9998, name="Ghost")]))
    row_number = result["unknown_employee_errors"][0]["row"]
    with pytest.raises(svc.SimulationValidationError):
        svc.apply_corrections(
            result["simulation_id"], corrections={str(row_number): 424242},
            simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"],
            digital_twin_repo=repos["digital_twin_repo"], submission_repo=repos["submission_repo"], batch_repo=repos["batch_repo"],
        )


def test_apply_corrections_cancel(repos):
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9998, name="Ghost")]))
    cancelled = svc.apply_corrections(
        result["simulation_id"], cancel=True,
        simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"],
        digital_twin_repo=repos["digital_twin_repo"], submission_repo=repos["submission_repo"], batch_repo=repos["batch_repo"],
    )
    assert cancelled["status"] == "cancelled"


def test_apply_corrections_on_completed_simulation_raises_conflict(repos):
    _seed_employee(repos, 9301)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301)]))
    assert result["status"] == "completed"
    with pytest.raises(svc.SimulationConflictError):
        svc.apply_corrections(
            result["simulation_id"], cancel=True,
            simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"],
            digital_twin_repo=repos["digital_twin_repo"], submission_repo=repos["submission_repo"], batch_repo=repos["batch_repo"],
        )


def test_apply_corrections_unknown_simulation_raises_not_found(repos):
    with pytest.raises(svc.SimulationNotFoundError):
        svc.apply_corrections(
            "does-not-exist", cancel=True,
            simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"],
            digital_twin_repo=repos["digital_twin_repo"], submission_repo=repos["submission_repo"], batch_repo=repos["batch_repo"],
        )


# ---------------------------------------------------------------------------
# Availability conflicts / resolve flow
# ---------------------------------------------------------------------------

def test_no_confirmed_batch_means_no_conflicts_and_immediate_completion(repos):
    _seed_employee(repos, 9301)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301)]))
    assert result["status"] == "completed"
    assert result["availability_conflicts"] == []
    assert "overall_simulation_score" in result


def test_conflict_when_not_submitted_available(repos):
    _seed_employee(repos, 9301)
    batch = repos["batch_repo"].create({"batch_id": "b1"})
    repos["submission_repo"].create({
        "employee_id": 9301, "date": MONDAY.isoformat(), "shift_type": "Morning",
        "available": False, "batch_id": batch["batch_id"],
    })
    repos["batch_repo"].confirm(batch["batch_id"])

    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301, d=MONDAY, shift_type="Morning")]))
    assert result["status"] == "pending_confirmation"
    assert len(result["availability_conflicts"]) == 1
    assert "unavailable" in result["availability_conflicts"][0]["reason"]
    assert "overall_simulation_score" not in result


def test_conflict_when_no_submission_at_all_for_that_date(repos):
    _seed_employee(repos, 9301)
    batch = repos["batch_repo"].create({"batch_id": "b1"})
    repos["submission_repo"].create({
        "employee_id": 9301, "date": MONDAY.isoformat(), "shift_type": "Morning",
        "available": True, "batch_id": batch["batch_id"],
    })
    repos["batch_repo"].confirm(batch["batch_id"])

    # Same date has submission data, but for a different employee -> conflict "didn't submit"
    _seed_employee(repos, 9302)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9302, d=MONDAY, shift_type="Morning")]))
    assert result["status"] == "pending_confirmation"
    assert "did not submit" in result["availability_conflicts"][0]["reason"]


def test_no_matching_batch_data_for_date_skips_check(repos):
    _seed_employee(repos, 9301)
    batch = repos["batch_repo"].create({"batch_id": "b1"})
    repos["submission_repo"].create({
        "employee_id": 9301, "date": MONDAY.isoformat(), "shift_type": "Morning",
        "available": True, "batch_id": batch["batch_id"],
    })
    repos["batch_repo"].confirm(batch["batch_id"])

    # Different date entirely, with no submission data at all for it.
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301, d=TUESDAY, shift_type="Morning")]))
    assert result["status"] == "completed"


def test_resolve_partial_approval_stays_pending(repos):
    _seed_employee(repos, 9301)
    _seed_employee(repos, 9302)
    batch = repos["batch_repo"].create({"batch_id": "b1"})
    repos["submission_repo"].create({"employee_id": 9301, "date": MONDAY.isoformat(), "shift_type": "Morning", "available": False, "batch_id": batch["batch_id"]})
    repos["submission_repo"].create({"employee_id": 9302, "date": MONDAY.isoformat(), "shift_type": "Morning", "available": False, "batch_id": batch["batch_id"]})
    repos["batch_repo"].confirm(batch["batch_id"])

    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301, d=MONDAY), _row(2, 9302, d=MONDAY)]))
    assert len(result["availability_conflicts"]) == 2
    first_id = result["availability_conflicts"][0]["conflict_id"]

    resolved = svc.resolve_simulation(
        result["simulation_id"], approve_conflict_ids=[first_id],
        simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"], digital_twin_repo=repos["digital_twin_repo"],
    )
    assert resolved["status"] == "pending_confirmation"
    assert resolved["approved_conflict_ids"] == [first_id]


def test_resolve_full_approval_completes(repos):
    _seed_employee(repos, 9301)
    batch = repos["batch_repo"].create({"batch_id": "b1"})
    repos["submission_repo"].create({"employee_id": 9301, "date": MONDAY.isoformat(), "shift_type": "Morning", "available": False, "batch_id": batch["batch_id"]})
    repos["batch_repo"].confirm(batch["batch_id"])

    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301, d=MONDAY)]))
    conflict_id = result["availability_conflicts"][0]["conflict_id"]

    resolved = svc.resolve_simulation(
        result["simulation_id"], approve_conflict_ids=[conflict_id],
        simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"], digital_twin_repo=repos["digital_twin_repo"],
    )
    assert resolved["status"] == "completed"
    assert "overall_simulation_score" in resolved


def test_resolve_cancel(repos):
    _seed_employee(repos, 9301)
    batch = repos["batch_repo"].create({"batch_id": "b1"})
    repos["submission_repo"].create({"employee_id": 9301, "date": MONDAY.isoformat(), "shift_type": "Morning", "available": False, "batch_id": batch["batch_id"]})
    repos["batch_repo"].confirm(batch["batch_id"])

    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301, d=MONDAY)]))
    resolved = svc.resolve_simulation(
        result["simulation_id"], cancel=True,
        simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"], digital_twin_repo=repos["digital_twin_repo"],
    )
    assert resolved["status"] == "cancelled"


def test_resolve_unknown_conflict_id_rejected(repos):
    _seed_employee(repos, 9301)
    batch = repos["batch_repo"].create({"batch_id": "b1"})
    repos["submission_repo"].create({"employee_id": 9301, "date": MONDAY.isoformat(), "shift_type": "Morning", "available": False, "batch_id": batch["batch_id"]})
    repos["batch_repo"].confirm(batch["batch_id"])

    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301, d=MONDAY)]))
    with pytest.raises(svc.SimulationValidationError):
        svc.resolve_simulation(
            result["simulation_id"], approve_conflict_ids=["does-not-exist"],
            simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"], digital_twin_repo=repos["digital_twin_repo"],
        )


def test_resolve_already_completed_raises_conflict(repos):
    _seed_employee(repos, 9301)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301)]))
    assert result["status"] == "completed"
    with pytest.raises(svc.SimulationConflictError):
        svc.resolve_simulation(
            result["simulation_id"], approve_conflict_ids=[],
            simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"], digital_twin_repo=repos["digital_twin_repo"],
        )


def test_resolve_unknown_simulation_raises_not_found(repos):
    with pytest.raises(svc.SimulationNotFoundError):
        svc.resolve_simulation(
            "does-not-exist", cancel=True,
            simulation_repo=repos["simulation_repo"], employee_repo=repos["employee_repo"], digital_twin_repo=repos["digital_twin_repo"],
        )


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def test_metrics_present_and_reasonable(repos):
    _seed_employee(repos, 9301, twin_overrides={"reliability_score": 90.0})
    _seed_employee(repos, 9302, twin_overrides={"reliability_score": 90.0})
    rows = [_row(1, 9301, d=MONDAY, shift_type="Morning"), _row(2, 9302, d=MONDAY, shift_type="Morning")]
    result = _run(repos, file_bytes=_csv_bytes(rows))

    assert result["staffing_coverage_percentage"] >= 0
    assert result["team_performance_score"] > 0
    assert result["overall_simulation_score"] >= 0
    assert result["team_chemistry_score"] is not None  # 2 twin-having members on the same shift
    assert "9301" in result["twin_snapshot"] or 9301 in {int(k) for k in result["twin_snapshot"]}


def test_staffing_coverage_matches_config(repos):
    _seed_employee(repos, 9301)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301, d=MONDAY, shift_type="Morning")]))
    required = scheduling_svc._required_count_for(BRANCH_ID, MONDAY.strftime("%A"), "Morning")
    assert result["shifts"][0]["required_employee_count"] == required
    assert result["staffing_coverage_percentage"] == round(1 / required * 100, 1)


def test_staffing_coverage_uses_per_weekday_requirement(repos):
    # Branch 5 (Haifa) requires 3 for Thursday Evening under the new
    # per-weekday config, not the old flat default.
    today = date.today()
    thursday = today + timedelta(days=((3 - today.weekday()) % 7 or 7))
    _seed_employee(repos, 9302)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9302, d=thursday, shift_type="Evening", branch_id=5)]))
    assert result["shifts"][0]["required_employee_count"] == 3


def test_staffing_coverage_zero_required_on_closed_day(repos):
    # Branch 5 (Haifa) has no Friday Evening shift at all -- required is 0,
    # not fabricated from a flat default.
    today = date.today()
    friday = today + timedelta(days=((4 - today.weekday()) % 7 or 7))
    _seed_employee(repos, 9303)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9303, d=friday, shift_type="Evening", branch_id=5)]))
    assert result["shifts"][0]["required_employee_count"] == 0


def test_single_member_shift_has_no_chemistry_score(repos):
    _seed_employee(repos, 9301)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301)]))
    assert result["shifts"][0]["chemistry_score"] is None


def test_burnout_high_for_six_consecutive_days(repos):
    _seed_employee(repos, 9301)
    rows = [_row(i + 1, 9301, d=MONDAY + timedelta(days=i)) for i in range(6)]
    result = _run(repos, file_bytes=_csv_bytes(rows))

    workload = next(w for w in result["employee_workload_distribution"] if w["employee_id"] == 9301)
    assert workload["longest_consecutive_days"] == 6
    assert workload["burnout_high_risk"] is True
    assert result["burnout_risk_score"] >= 70


def test_burnout_low_for_single_shift(repos):
    _seed_employee(repos, 9301)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301)]))
    workload = result["employee_workload_distribution"][0]
    assert workload["burnout_high_risk"] is False


def test_high_risk_shift_flagged_for_understaffing(repos):
    _seed_employee(repos, 9301)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301, d=MONDAY, shift_type="Morning")]))
    # branch 1 requires 4 for Morning historically -- 1 assigned employee is understaffed
    assert len(result["high_risk_shifts"]) == 1
    assert result["high_risk_shifts"][0]["staffing_status"] in ("understaffed", "unfilled")


def test_workload_distribution_uses_real_hours_from_file(repos):
    _seed_employee(repos, 9301)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301, hours=6.5)]))
    workload = result["employee_workload_distribution"][0]
    assert workload["total_hours_worked"] == 6.5


def test_explanations_present_for_every_metric(repos):
    _seed_employee(repos, 9301)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301)]))
    for key in [
        "predicted_weekly_sales_ils", "team_performance_score", "team_chemistry_score",
        "staffing_coverage_percentage", "burnout_risk_score", "overall_simulation_score",
    ]:
        assert key in result["explanations"]
        assert isinstance(result["explanations"][key], str) and result["explanations"][key]


def test_deterministic_repeatability(repos):
    _seed_employee(repos, 9301)
    rows = [_row(1, 9301, d=MONDAY, shift_type="Morning")]
    first = _run(repos, file_bytes=_csv_bytes(rows))
    second = _run(repos, file_bytes=_csv_bytes(rows))

    def _strip(record):
        return {k: v for k, v in record.items() if k not in ("simulation_id", "created_at", "resolved_at")}

    assert _strip(first) == _strip(second)


# ---------------------------------------------------------------------------
# run-from-schedule path
# ---------------------------------------------------------------------------

def test_run_from_schedule_id(repos):
    _seed_employee(repos, 9301)
    repos["cycle_repo"].create({
        "scheduling_cycle_id": "cycle-9001",
        "submission_batch_id": "batch-abc123",
        "branch_id": BRANCH_ID,
        "branch_city": BRANCH_CITY,
        "week_start": MONDAY.isoformat(),
        "week_end": (MONDAY + timedelta(days=6)).isoformat(),
    })
    repos["schedule_repo"].create({
        "schedule_id": "sched-9001",
        "scheduling_cycle_id": "cycle-9001",
        "week_start": MONDAY.isoformat(),
        "week_end": (MONDAY + timedelta(days=6)).isoformat(),
        "branch_id": BRANCH_ID,
        "branch_city": BRANCH_CITY,
        "shifts": [{
            "date": MONDAY.isoformat(), "day_of_week": MONDAY.strftime("%A"), "shift_type": "Morning",
            "required_employee_count": 1,
            "assigned_employees": [{"employee_id": 9301, "full_name": "Employee 9301"}],
        }],
    })

    result = _run(repos, schedule_id="sched-9001")
    assert result["source"] == "schedule_export"
    assert result["source_schedule_id"] == "sched-9001"
    # Traceability lineage: Shift Requests batch -> scheduling cycle ->
    # schedule -> simulation, denormalized onto the simulation record so
    # one record answers "which import produced this simulation" without
    # a multi-hop lookup.
    assert result["source_scheduling_cycle_id"] == "cycle-9001"
    assert result["source_submission_batch_id"] == "batch-abc123"
    assert result["status"] == "completed"
    assert result["shifts"][0]["assigned_count"] == 1


def test_run_from_unknown_schedule_id_raises_not_found(repos):
    with pytest.raises(svc.SimulationNotFoundError):
        _run(repos, schedule_id="does-not-exist")


def test_run_requires_exactly_one_input(repos):
    _seed_employee(repos, 9301)
    with pytest.raises(svc.SimulationValidationError):
        _run(repos, file_bytes=None, schedule_id=None)
    with pytest.raises(svc.SimulationValidationError):
        _run(repos, file_bytes=_csv_bytes([_row(1, 9301)]), schedule_id="sched-9001")


# ---------------------------------------------------------------------------
# Persistence / listing
# ---------------------------------------------------------------------------

def test_list_and_get_simulations(repos):
    _seed_employee(repos, 9301)
    result = _run(repos, file_bytes=_csv_bytes([_row(1, 9301)]))

    listed = svc.list_simulations(simulation_repo=repos["simulation_repo"])
    assert any(s["simulation_id"] == result["simulation_id"] for s in listed)

    fetched = svc.get_simulation(result["simulation_id"], simulation_repo=repos["simulation_repo"])
    assert fetched["simulation_id"] == result["simulation_id"]


def test_get_unknown_simulation_raises_not_found(repos):
    with pytest.raises(svc.SimulationNotFoundError):
        svc.get_simulation("does-not-exist", simulation_repo=repos["simulation_repo"])
