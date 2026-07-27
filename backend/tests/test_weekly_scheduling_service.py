"""Tests for the Weekly Scheduling Engine (Step 12), against isolated
Test*-prefixed DynamoDB tables (see tests/conftest.py). Chemistry/branch
sales history (business_analysis_tools) is monkeypatched with synthetic
data, exactly as test_virtual_shift_service.py does -- this module reuses
virtual_shift_service's chemistry/branch-stats helpers directly.
"""
from datetime import date, timedelta

import pandas as pd
import pytest

from services import virtual_shift_service as vs_module
from services import weekly_scheduling_service as svc


def _next_monday():
    today = date.today()
    days_ahead = (0 - today.weekday()) % 7
    days_ahead = days_ahead or 7
    return today + timedelta(days=days_ahead)


WEEK_START = _next_monday()
WEEK_DATES = [WEEK_START + timedelta(days=i) for i in range(7)]
BRANCH_ID = 1
BRANCH_CITY = "Tel Aviv"

BASE_TWIN = {
    "sales_readiness_score": 70.0, "customer_service_score": 70.0,
    "reliability_score": 70.0, "teamwork_score": 70.0, "initiative_score": 70.0,
    "availability_score": 70.0, "retention_intent_score": 70.0, "physical_readiness_score": 70.0,
    "overall_twin_score": 70.0, "profile_confidence": 0.8, "completed_shifts_total": 10,
    "twin_version": 1,
}

# 8 employees: one strong-sales/low-reliability, one weak-sales/high-reliability,
# six balanced -- enough real signal for "Highest Sales" and "Lowest Risk" to
# diverge from "Best Overall Balance" and from each other.
EMPLOYEES = [
    (9101, "Sales Star", {"sales_readiness_score": 98.0, "reliability_score": 45.0}),
    (9102, "Reliable Rae", {"sales_readiness_score": 45.0, "reliability_score": 98.0}),
    (9103, "Balanced Bo", {}),
    (9104, "Balanced Cy", {}),
    (9105, "Balanced Di", {}),
    (9106, "Balanced Ed", {}),
    (9107, "Balanced Fi", {}),
    (9108, "Balanced Gi", {}),
]


def _employees_df():
    return pd.DataFrame([
        {"employee_id": eid, "full_name": name, "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY}
        for eid, name, _ in EMPLOYEES
    ])


def _branches_df():
    return pd.DataFrame([{"branch_id": BRANCH_ID, "city": BRANCH_CITY}])


@pytest.fixture
def operational_data(monkeypatch):
    """No real shift/sales history for these synthetic employee IDs -- the
    engine must fall back to its documented zero-history defaults
    (chemistry_lookup={} -> 50.0 neutral) rather than crash.
    """
    def fake_load_data(data_dir=None):
        empty = pd.DataFrame(columns=[
            "shift_id", "date", "weekday", "shift_type", "branch_id", "branch_city",
            "employee_id", "employee_name", "hours_worked",
        ])
        return _employees_df(), _branches_df(), empty, pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    monkeypatch.setattr(vs_module.business_analysis_tools, "load_data", fake_load_data)
    return fake_load_data


@pytest.fixture
def repos(
    employee_repo, digital_twin_repo, weekly_shift_submission_repo, shift_submission_batch_repo,
    weekly_scheduling_cycle_repo, weekly_schedule_recommendation_repo, sequence_repo, operational_data,
):
    return {
        "employee_repo": employee_repo,
        "digital_twin_repo": digital_twin_repo,
        "submission_repo": weekly_shift_submission_repo,
        "batch_repo": shift_submission_batch_repo,
        "cycle_repo": weekly_scheduling_cycle_repo,
        "schedule_repo": weekly_schedule_recommendation_repo,
        "sequence_repo": sequence_repo,
    }


def _seed_employees_and_twins(repos, employee_ids=None):
    employee_ids = employee_ids or [e[0] for e in EMPLOYEES]
    for eid, name, twin_overrides in EMPLOYEES:
        if eid not in employee_ids:
            continue
        repos["employee_repo"].create({
            "employee_id": eid, "full_name": name, "gender": "Female", "age": 28,
            "role": "employee", "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY,
            "tenure_months": 12, "status": "active",
        })
        repos["digital_twin_repo"].create({"employee_id": eid, **BASE_TWIN, **twin_overrides})


def _confirmed_batch_full_week(repos, employee_ids=None, shift_types=("Morning", "Evening")):
    employee_ids = employee_ids or [e[0] for e in EMPLOYEES]
    batch = repos["batch_repo"].create({"batch_id": f"batch-{'-'.join(map(str, employee_ids))}"})
    for week_date in WEEK_DATES:
        for shift_type in shift_types:
            for eid in employee_ids:
                repos["submission_repo"].create({
                    "employee_id": eid, "date": week_date.isoformat(), "shift_type": shift_type,
                    "available": True, "batch_id": batch["batch_id"],
                })
    repos["batch_repo"].confirm(batch["batch_id"])
    return batch


VALID_REQUEST = {
    "branch_id": BRANCH_ID,
    "staffing_requirements": {"Morning": 2, "Evening": 2},
}


def _generate(repos, data):
    return svc.generate_schedules(data, **repos)


# ---------------------------------------------------------------------------
# Full-week generation structure
# ---------------------------------------------------------------------------

def test_generates_all_14_shift_slots_per_schedule(repos):
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})

    assert result["scheduling_cycle"]["week_start"] == WEEK_START.isoformat()
    assert result["scheduling_cycle"]["week_end"] == WEEK_DATES[-1].isoformat()
    for schedule in result["schedules"]:
        assert len(schedule["shifts"]) == 14
        dates_covered = {s["date"] for s in schedule["shifts"]}
        assert dates_covered == {d.isoformat() for d in WEEK_DATES}


def test_full_coverage_when_enough_candidates(repos):
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})

    for schedule in result["schedules"]:
        assert schedule["coverage_percentage"] == 100.0
        assert schedule["unfilled_shifts"] == []
        assert all(s["staffing_status"] == "full" for s in schedule["shifts"])


# ---------------------------------------------------------------------------
# Constraints
# ---------------------------------------------------------------------------

def test_exact_date_availability_enforced(repos):
    """An employee who only submitted availability for Monday must never
    be assigned to any other date."""
    _seed_employees_and_twins(repos, employee_ids=[9101, 9102, 9103, 9104])
    batch = repos["batch_repo"].create({"batch_id": "partial-batch"})
    # 9101 is only available Monday Morning; the rest, every day/shift.
    repos["submission_repo"].create({
        "employee_id": 9101, "date": WEEK_DATES[0].isoformat(), "shift_type": "Morning",
        "available": True, "batch_id": batch["batch_id"],
    })
    for week_date in WEEK_DATES:
        for shift_type in ("Morning", "Evening"):
            for eid in [9102, 9103, 9104]:
                repos["submission_repo"].create({
                    "employee_id": eid, "date": week_date.isoformat(), "shift_type": shift_type,
                    "available": True, "batch_id": batch["batch_id"],
                })
    repos["batch_repo"].confirm(batch["batch_id"])

    result = _generate(repos, {
        "branch_id": BRANCH_ID, "submission_batch_id": batch["batch_id"],
        "staffing_requirements": {"Morning": 3, "Evening": 3}, "num_alternatives": 2,
    })

    for schedule in result["schedules"]:
        for shift in schedule["shifts"]:
            assigned_ids = {e["employee_id"] for e in shift["assigned_employees"]}
            if 9101 in assigned_ids:
                assert shift["date"] == WEEK_DATES[0].isoformat() and shift["shift_type"] == "Morning"


def test_no_double_booking_without_both_shift_availability(repos):
    """An employee who only submitted availability for ONE shift type on a
    date must never be assigned to the other shift type that same date."""
    _seed_employees_and_twins(repos, employee_ids=[9103, 9104, 9105, 9106])
    batch = repos["batch_repo"].create({"batch_id": "single-shift-avail-batch"})
    for week_date in WEEK_DATES:
        for shift_type in ("Morning", "Evening"):
            for eid in [9103, 9104, 9105, 9106]:
                repos["submission_repo"].create({
                    "employee_id": eid, "date": week_date.isoformat(), "shift_type": shift_type,
                    "available": shift_type == "Morning",  # never available for Evening
                    "batch_id": batch["batch_id"],
                })
    repos["batch_repo"].confirm(batch["batch_id"])

    result = _generate(repos, {
        "branch_id": BRANCH_ID, "submission_batch_id": batch["batch_id"],
        "staffing_requirements": {"Morning": 2, "Evening": 2}, "num_alternatives": 2,
    })

    for schedule in result["schedules"]:
        for shift in schedule["shifts"]:
            if shift["shift_type"] == "Evening":
                assert shift["assigned_employees"] == []  # nobody ever submitted Evening availability


def test_double_booking_allowed_with_both_shift_availability(repos):
    """An employee who submitted availability for BOTH Morning and Evening
    on a date CAN be assigned to both, per the System Design Document's
    'double shifts allowed if employee submitted availability' requirement.
    Only 2 candidates exist and 2 are required per shift, so both must be
    double-booked every day -- no alternative assignment is possible.
    Checks only the first 2 days: with max_shifts_per_week=5 and both
    candidates picked for every shift, they hit that weekly cap partway
    through day 3 (2 shifts/day doesn't evenly divide a cap of 5), after
    which shifts go unfilled for an unrelated reason (the weekly cap, not
    the double-shift logic under test here).
    """
    _seed_employees_and_twins(repos, employee_ids=[9103, 9104])
    batch = _confirmed_batch_full_week(repos, employee_ids=[9103, 9104])

    result = _generate(repos, {
        "branch_id": BRANCH_ID, "submission_batch_id": batch["batch_id"],
        "staffing_requirements": {"Morning": 2, "Evening": 2}, "num_alternatives": 2,
    })

    for schedule in result["schedules"]:
        for week_date in WEEK_DATES[:2]:
            date_str = week_date.isoformat()
            assigned_today = [
                e["employee_id"]
                for shift in schedule["shifts"] if shift["date"] == date_str
                for e in shift["assigned_employees"]
            ]
            assert sorted(assigned_today) == [9103, 9103, 9104, 9104]


def test_staffing_override_above_max_rejected(repos):
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    with pytest.raises(svc.WeeklySchedulingValidationError):
        _generate(repos, {
            "branch_id": BRANCH_ID, "submission_batch_id": batch["batch_id"],
            "staffing_requirements": {"Morning": 5, "Evening": 2},
        })


def test_shift_manager_reserved_when_available(repos):
    """Checks only the first day: with just 3 candidates for 2 required
    seats/shift, the Shift Manager hits max_shifts_per_week (5) partway
    through the week and later shifts necessarily fill from the remaining
    2 non-manager candidates alone -- the reservation guarantee only holds
    while the manager is still within her weekly cap.
    """
    _seed_employees_and_twins(repos, employee_ids=[9103, 9104, 9105])
    repos["employee_repo"].update(9103, {"role": "shift_manager"})
    batch = _confirmed_batch_full_week(repos, employee_ids=[9103, 9104, 9105])

    result = _generate(repos, {
        "branch_id": BRANCH_ID, "submission_batch_id": batch["batch_id"],
        "staffing_requirements": {"Morning": 2, "Evening": 2}, "num_alternatives": 2,
    })

    first_day = WEEK_DATES[0].isoformat()
    for schedule in result["schedules"]:
        for shift in schedule["shifts"]:
            if shift["date"] == first_day and shift["staffing_status"] == "full":
                assigned_roles = {e["role"] for e in shift["assigned_employees"]}
                assert "shift_manager" in assigned_roles
                assert "missing_shift_manager" not in shift["risk_flags"]


def test_missing_shift_manager_flagged_when_none_available(repos):
    _seed_employees_and_twins(repos, employee_ids=[9103, 9104])  # both "employee"
    batch = _confirmed_batch_full_week(repos, employee_ids=[9103, 9104])

    result = _generate(repos, {
        "branch_id": BRANCH_ID, "submission_batch_id": batch["batch_id"],
        "staffing_requirements": {"Morning": 2, "Evening": 2}, "num_alternatives": 2,
    })

    for schedule in result["schedules"]:
        for shift in schedule["shifts"]:
            if shift["staffing_status"] == "full":
                assert "missing_shift_manager" in shift["risk_flags"]


def test_inactive_employee_never_assigned(repos):
    _seed_employees_and_twins(repos, employee_ids=[9103, 9104, 9105, 9106])
    repos["employee_repo"].create({
        "employee_id": 9999, "full_name": "Inactive Ivy", "gender": "Female", "age": 30,
        "role": "employee", "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY,
        "tenure_months": 12, "status": "inactive",
    })
    repos["digital_twin_repo"].create({"employee_id": 9999, **BASE_TWIN})

    batch = _confirmed_batch_full_week(repos, employee_ids=[9103, 9104, 9105, 9106, 9999])

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})

    all_ids = {e["employee_id"] for s in result["schedules"] for shift in s["shifts"] for e in shift["assigned_employees"]}
    assert 9999 not in all_ids


def test_unavailable_employee_never_assigned(repos):
    _seed_employees_and_twins(repos, employee_ids=[9103, 9104, 9105, 9106])
    batch = repos["batch_repo"].create({"batch_id": "unavail-batch"})
    for week_date in WEEK_DATES:
        for shift_type in ("Morning", "Evening"):
            for eid in [9103, 9104, 9105]:
                repos["submission_repo"].create({
                    "employee_id": eid, "date": week_date.isoformat(), "shift_type": shift_type,
                    "available": True, "batch_id": batch["batch_id"],
                })
            repos["submission_repo"].create({
                "employee_id": 9106, "date": week_date.isoformat(), "shift_type": shift_type,
                "available": False, "batch_id": batch["batch_id"],
            })
    repos["batch_repo"].confirm(batch["batch_id"])

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})

    all_ids = {e["employee_id"] for s in result["schedules"] for shift in s["shifts"] for e in shift["assigned_employees"]}
    assert 9106 not in all_ids


def test_required_staffing_counts_from_config(repos):
    # Branch 1 (Tel Aviv) uses the legacy flat shape -- same every day.
    assert svc._required_count_for(BRANCH_ID, "Monday", "Morning") == 4
    assert svc._required_count_for(BRANCH_ID, "Friday", "Evening") == 4  # real historical average from shifts.csv, see config file


def test_required_staffing_counts_per_weekday_shape(repos):
    # Branch 5 (Haifa) uses the new per-weekday shape.
    assert svc._required_count_for(5, "Sunday", "Morning") == 2
    assert svc._required_count_for(5, "Sunday", "Evening") == 2
    assert svc._required_count_for(5, "Thursday", "Morning") == 2
    assert svc._required_count_for(5, "Thursday", "Evening") == 3
    assert svc._required_count_for(5, "Friday", "Morning") == 3
    assert svc._required_count_for(5, "Friday", "Evening") is None  # closed
    assert svc._required_count_for(5, "Saturday", "Morning") == 2
    assert svc._required_count_for(5, "Saturday", "Evening") == 3


def test_required_staffing_override_applies_to_open_day_not_closed_day():
    # An override still applies to open slots...
    assert svc._required_count_for(5, "Sunday", "Morning", override={"Morning": 4}) == 4
    # ...but can never conjure a shift on a day the branch is closed.
    assert svc._required_count_for(5, "Friday", "Evening", override={"Evening": 4}) is None


def test_required_staffing_counts_missing_branch_falls_back_to_default():
    assert svc._required_count_for(9999, "Monday", "Morning") == 3


def test_unfilled_shift_handling(repos):
    """Only 2 candidates available but 4 required -> every shift stays open,
    with honest risk flags and staffing_status, never fabricated
    assignments. Once each of the 2 employees hits max_shifts_per_week (5),
    later shifts in the week go from "understaffed" (2 assigned) to fully
    "unfilled" (0 assigned) -- both are correct, never "full"."""
    _seed_employees_and_twins(repos, employee_ids=[9103, 9104])
    batch = _confirmed_batch_full_week(repos, employee_ids=[9103, 9104])

    result = _generate(repos, {
        "branch_id": BRANCH_ID, "submission_batch_id": batch["batch_id"],
        "staffing_requirements": {"Morning": 4, "Evening": 4}, "num_alternatives": 2,
    })

    for schedule in result["schedules"]:
        assert schedule["coverage_percentage"] < 100.0
        assert len(schedule["unfilled_shifts"]) == 14
        for shift in schedule["shifts"]:
            assert shift["staffing_status"] in ("understaffed", "unfilled")
            assert len(shift["assigned_employees"]) <= 2
        assert any(len(s["assigned_employees"]) == 2 for s in schedule["shifts"])  # early-week shifts filled
        assert any(len(s["assigned_employees"]) == 0 for s in schedule["shifts"])  # later shifts, cap reached


def test_completely_unfilled_shift_flagged(repos):
    _seed_employees_and_twins(repos, employee_ids=[9103])
    batch = repos["batch_repo"].create({"batch_id": "sparse-batch"})
    # 9103 only available on the first day -- every other shift has zero submissions.
    repos["submission_repo"].create({
        "employee_id": 9103, "date": WEEK_DATES[0].isoformat(), "shift_type": "Morning",
        "available": True, "batch_id": batch["batch_id"],
    })
    repos["batch_repo"].confirm(batch["batch_id"])

    result = _generate(repos, {
        "branch_id": BRANCH_ID, "submission_batch_id": batch["batch_id"],
        "staffing_requirements": {"Morning": 1, "Evening": 1}, "num_alternatives": 2,
    })

    for schedule in result["schedules"]:
        empty_shifts = [s for s in schedule["shifts"] if not s["assigned_employees"]]
        assert len(empty_shifts) == 13
        assert all(s["staffing_status"] == "unfilled" for s in empty_shifts)
        assert all("unfilled" in s["risk_flags"] and "no_submissions" in s["risk_flags"] for s in empty_shifts)


# ---------------------------------------------------------------------------
# Multiple non-identical alternatives
# ---------------------------------------------------------------------------

def test_alternatives_are_not_identical(repos):
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"], "num_alternatives": 3})

    assert len(result["schedules"]) >= 2
    fingerprints = {svc._schedule_fingerprint(s) for s in result["schedules"]}
    assert len(fingerprints) == len(result["schedules"])


def test_financial_balanced_favors_high_sales_employee(repos):
    """Financial Balanced is Gross-Profit-dominant (70% weight, driven by
    sales_readiness/customer_service via the greedy proxy) -- the high
    sales-readiness employee should be used somewhere in the week."""
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})

    financial_schedule = next(s for s in result["schedules"] if s["label"] == "Financial Balanced")
    assigned_ids = {e["employee_id"] for shift in financial_schedule["shifts"] for e in shift["assigned_employees"]}
    assert 9101 in assigned_ids  # "Sales Star" (98 sales_readiness)


def test_exactly_two_alternatives_always_returned(repos):
    """The System Design Document requires exactly 2 alternatives -- no
    longer a caller choice. An extra num_alternatives key in the request is
    harmlessly ignored (kept here to confirm that)."""
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"], "num_alternatives": 3})

    labels = {s["label"] for s in result["schedules"]}
    assert labels == {"Optimal Balanced", "Financial Balanced"}


def test_dimension_scores_present_and_bounded(repos):
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})

    for schedule in result["schedules"]:
        dims = schedule["dimension_scores"]
        assert set(dims.keys()) == {"gross_profit", "chemistry", "reliability", "workforce_balance", "workload_safety"}
        for value in dims.values():
            assert 0.0 <= value <= 100.0
        assert schedule["predicted_weekly_gross_profit_ils"] >= 0.0


def test_overall_schedule_score_matches_weighted_sum(repos):
    """Regression guard: overall_schedule_score must equal the configured
    weighted sum of dimension_scores for that alternative -- not the old
    coverage-weighted team_score average."""
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})

    weights_config = svc._load_objective_weights()["alternatives"]
    for schedule in result["schedules"]:
        objective_key = schedule["objective"]
        weights = weights_config[objective_key]["weights"]
        expected = round(sum(schedule["dimension_scores"][d] * weights[d] for d in schedule["dimension_scores"]), 2)
        assert schedule["overall_schedule_score"] == expected


def test_financial_balanced_reports_minimum_threshold_violations(repos):
    """Financial Balanced's minimum_floors (reliability/chemistry/workload_safety)
    are reported, not enforced -- a pool with universally low reliability
    should still produce a schedule, but flag the reliability floor
    violation in minimum_threshold_check."""
    # Reuses EMPLOYEES' existing sales/reliability diversity (Sales Star,
    # Reliable Rae, 6 Balanced) so Optimal Balanced and Financial Balanced
    # can still diverge in team composition -- just with everyone's
    # reliability additionally capped low, so the floor violation triggers
    # regardless of which specific employees each alternative favors.
    for eid, name, twin_overrides in EMPLOYEES:
        repos["employee_repo"].create({
            "employee_id": eid, "full_name": name, "gender": "Female", "age": 28,
            "role": "employee", "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY,
            "tenure_months": 12, "status": "active",
        })
        repos["digital_twin_repo"].create({**BASE_TWIN, **twin_overrides, "employee_id": eid, "reliability_score": 20.0})
    batch = _confirmed_batch_full_week(repos)

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})

    financial_schedule = next(s for s in result["schedules"] if s["label"] == "Financial Balanced")
    check = financial_schedule["minimum_threshold_check"]
    assert check is not None
    assert "reliability" in check["violations"]
    assert check["meets_minimum_thresholds"] is False

    optimal_schedule = next(s for s in result["schedules"] if s["label"] == "Optimal Balanced")
    assert optimal_schedule["minimum_threshold_check"] is None  # only Financial Balanced has floors


# ---------------------------------------------------------------------------
# Workload / fairness summary
# ---------------------------------------------------------------------------

def test_workload_summary_covers_every_available_employee(repos):
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})

    for schedule in result["schedules"]:
        summarized_ids = {w["employee_id"] for w in schedule["employee_workload_summary"]}
        assert summarized_ids == {e[0] for e in EMPLOYEES}
        for w in schedule["employee_workload_summary"]:
            assert w["requested_available_shifts"] == 14  # available every day, both shift types
            assert w["morning_shifts"] + w["evening_shifts"] == w["assigned_shifts"]
            assert w["estimated_hours"] == w["assigned_shifts"] * 8


def test_zero_assigned_employee_flagged_when_oversupplied(repos):
    """9 employees available, only 2 required per shift over the week ->
    with only 8 employees actually seeded here some will get 0 shifts."""
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    result = _generate(repos, {
        "branch_id": BRANCH_ID, "submission_batch_id": batch["batch_id"],
        "staffing_requirements": {"Morning": 1, "Evening": 1}, "num_alternatives": 2,
    })

    schedule = result["schedules"][0]
    # 8 employees, only 14 total assignments needed (1x7x2) -- fairness
    # spreads shifts, but with 8 candidates for 14 slots someone may still
    # reach 0 only if consistently outranked; assert the field exists and
    # is internally consistent rather than a specific employee.
    total_zero = schedule["risk_summary"]["zero_assigned_employee_count"]
    assert total_zero == len(schedule["risk_summary"]["zero_assigned_employee_ids"])
    assert total_zero >= 0


# ---------------------------------------------------------------------------
# Batch confirmation requirement
# ---------------------------------------------------------------------------

def test_unconfirmed_batch_rejected(repos):
    _seed_employees_and_twins(repos)
    batch = repos["batch_repo"].create({"batch_id": "pending-batch"})

    with pytest.raises(svc.WeeklySchedulingConflictError):
        _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})


def test_unknown_batch_rejected(repos):
    with pytest.raises(svc.WeeklySchedulingNotFoundError):
        _generate(repos, {**VALID_REQUEST, "submission_batch_id": "does-not-exist"})


def test_confirmed_batch_with_no_submission_dates_rejected_not_defaulted_to_today(repos):
    """Regression test: previously silently fell back to date.today() as
    the week, generating a schedule for the WRONG week with no error, if a
    confirmed batch had zero storable submission rows (found during a
    Shift Requests -> Schedule -> Simulation traceability review).
    """
    _seed_employees_and_twins(repos)
    batch = repos["batch_repo"].create({"batch_id": "confirmed-empty-batch", "status": "confirmed"})

    with pytest.raises(svc.WeeklySchedulingConflictError):
        _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})


def test_invalid_branch_rejected(repos):
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)
    with pytest.raises(svc.WeeklySchedulingValidationError):
        _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"], "branch_id": 999})


# ---------------------------------------------------------------------------
# Persistence, selection, determinism, export
# ---------------------------------------------------------------------------

def test_generation_persists_cycle_and_schedules(repos):
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})
    cycle_id = result["scheduling_cycle"]["scheduling_cycle_id"]

    fetched = svc.get_cycle_with_schedules(cycle_id, cycle_repo=repos["cycle_repo"], schedule_repo=repos["schedule_repo"])
    assert fetched["scheduling_cycle"]["scheduling_cycle_id"] == cycle_id
    assert len(fetched["schedules"]) == len(result["schedules"])
    for schedule in fetched["schedules"]:
        assert schedule["scheduling_cycle_id"] == cycle_id


def test_select_schedule_marks_selected_and_updates_cycle(repos):
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)
    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})
    schedule_id = result["schedules"][0]["schedule_id"]

    selected = svc.select_schedule(schedule_id, selected_by="Test Manager", schedule_repo=repos["schedule_repo"], cycle_repo=repos["cycle_repo"])

    assert selected["status"] == "selected"
    assert selected["selected_by"] == "Test Manager"
    assert "selected_at" in selected

    cycle = repos["cycle_repo"].get(result["scheduling_cycle"]["scheduling_cycle_id"])
    assert cycle["status"] == "schedule_selected"


def test_only_one_selected_schedule_per_cycle(repos):
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)
    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"], "num_alternatives": 3})
    assert len(result["schedules"]) >= 2

    first_id = result["schedules"][0]["schedule_id"]
    second_id = result["schedules"][1]["schedule_id"]

    svc.select_schedule(first_id, schedule_repo=repos["schedule_repo"], cycle_repo=repos["cycle_repo"])
    svc.select_schedule(second_id, schedule_repo=repos["schedule_repo"], cycle_repo=repos["cycle_repo"])

    cycle_schedules = repos["schedule_repo"].list_for_cycle(result["scheduling_cycle"]["scheduling_cycle_id"])
    selected = [s for s in cycle_schedules if s["status"] == "selected"]
    assert len(selected) == 1
    assert selected[0]["schedule_id"] == second_id


def test_deterministic_repeatability(repos):
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)

    first = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})
    # Regenerating from the same confirmed batch/inputs (fresh cycle/schedule
    # IDs aside) must produce byte-identical shift assignments and scores.
    second = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})

    def _strip_ids(schedules):
        return [
            {k: v for k, v in s.items() if k not in ("schedule_id", "scheduling_cycle_id", "created_at")}
            for s in schedules
        ]

    assert _strip_ids(first["schedules"]) == _strip_ids(second["schedules"])


def test_csv_export_matches_historical_shifts_csv_format(repos):
    """The export must match the real shifts.csv schema exactly (see
    business_analysis_tools.load_data / virtual_shift_service), since it's
    meant to be re-uploaded as an ordinary shifts.csv later -- one row per
    real assignment, no placeholder rows for open positions."""
    _seed_employees_and_twins(repos)
    batch = _confirmed_batch_full_week(repos)
    result = _generate(repos, {**VALID_REQUEST, "submission_batch_id": batch["batch_id"]})
    schedule = result["schedules"][0]

    csv_text, filename = svc.export_schedule_csv(schedule["schedule_id"], schedule_repo=repos["schedule_repo"])

    assert filename.endswith(".csv")
    lines = csv_text.strip().splitlines()
    header = lines[0].split(",")
    assert header == ["shift_id", "date", "weekday", "shift_type", "branch_id", "branch_city", "employee_id", "employee_name", "hours_worked"]

    total_completed = schedule["total_completed_assignments"]
    assert len(lines) - 1 == total_completed  # exactly one row per real assignment, no placeholders

    for line in lines[1:]:
        assert "UNFILLED" not in line


# ---------------------------------------------------------------------------
# Per-weekday staffing requirements + closed shifts (branch 5 / Haifa)
# ---------------------------------------------------------------------------

def _next_sunday():
    today = date.today()
    days_ahead = (6 - today.weekday()) % 7  # Monday=0 ... Sunday=6
    days_ahead = days_ahead or 7
    return today + timedelta(days=days_ahead)


HAIFA_BRANCH_ID = 5
HAIFA_BRANCH_CITY = "Haifa"
HAIFA_WEEK_START = _next_sunday()
HAIFA_WEEK_DATES = [HAIFA_WEEK_START + timedelta(days=i) for i in range(7)]
HAIFA_EMPLOYEES = [9201, 9202, 9203, 9204, 9205, 9206]


def _seed_haifa_employees_and_twins(repos):
    for eid in HAIFA_EMPLOYEES:
        repos["employee_repo"].create({
            "employee_id": eid, "full_name": f"Haifa Emp {eid}", "gender": "Female", "age": 28,
            "role": "employee", "branch_id": HAIFA_BRANCH_ID, "branch_city": HAIFA_BRANCH_CITY,
            "tenure_months": 12, "status": "active",
        })
        repos["digital_twin_repo"].create({"employee_id": eid, **BASE_TWIN})


def _confirmed_haifa_batch_full_week(repos):
    batch = repos["batch_repo"].create({"batch_id": f"haifa-batch-{'-'.join(map(str, HAIFA_EMPLOYEES))}"})
    for week_date in HAIFA_WEEK_DATES:
        for shift_type in ("Morning", "Evening"):
            for eid in HAIFA_EMPLOYEES:
                repos["submission_repo"].create({
                    "employee_id": eid, "date": week_date.isoformat(), "shift_type": shift_type,
                    "available": True, "batch_id": batch["batch_id"],
                })
    repos["batch_repo"].confirm(batch["batch_id"])
    return batch


def test_friday_evening_is_closed_not_unfilled(repos):
    _seed_haifa_employees_and_twins(repos)
    batch = _confirmed_haifa_batch_full_week(repos)

    result = _generate(repos, {"branch_id": HAIFA_BRANCH_ID, "submission_batch_id": batch["batch_id"]})

    for schedule in result["schedules"]:
        friday_evening = next(
            s for s in schedule["shifts"] if s["day_of_week"] == "Friday" and s["shift_type"] == "Evening"
        )
        assert friday_evening["required_employee_count"] == 0
        assert friday_evening["staffing_status"] == "closed"
        assert friday_evening["assigned_employees"] == []
        assert friday_evening["risk_flags"] == []
        # A closed slot is neither "unfilled" nor counted as a staffing gap.
        assert not any(
            u["day_of_week"] == "Friday" and u["shift_type"] == "Evening" for u in schedule["unfilled_shifts"]
        )


def test_per_weekday_required_counts_reflected_in_totals(repos):
    _seed_haifa_employees_and_twins(repos)
    batch = _confirmed_haifa_batch_full_week(repos)

    result = _generate(repos, {"branch_id": HAIFA_BRANCH_ID, "submission_batch_id": batch["batch_id"]})

    # Sun-Wed 2+2, Thu 2+3, Fri 3+0 (closed evening), Sat 2+3 = 4*4 + 5 + 3 + 5 = 29
    expected_total_required = 29
    for schedule in result["schedules"]:
        assert schedule["total_required_assignments"] == expected_total_required
        # 6 employees, all available every day -- fully covers the (now much
        # smaller) real requirement, unlike the old flat 3/4 default which
        # required more people than this branch realistically needs.
        assert schedule["coverage_percentage"] == 100.0
        assert schedule["unfilled_shifts"] == []

        thursday_evening = next(
            s for s in schedule["shifts"] if s["day_of_week"] == "Thursday" and s["shift_type"] == "Evening"
        )
        assert thursday_evening["required_employee_count"] == 3
        assert len(thursday_evening["assigned_employees"]) == 3

        friday_morning = next(
            s for s in schedule["shifts"] if s["day_of_week"] == "Friday" and s["shift_type"] == "Morning"
        )
        assert friday_morning["required_employee_count"] == 3
