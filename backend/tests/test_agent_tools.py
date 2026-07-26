"""Tests for agent/tools/*.py -- every tool is a plain, directly-callable
function wrapping real, already-tested service/repository code. No LLM, no
graph, no mocking of business logic: these are contract tests proving each
tool's assumed schema matches the real backend's actual return shape.
"""
from datetime import date, timedelta

import pandas as pd
import pytest

from agent.tools import business_tools, employee_tools, planning_tools
from agent.tools.errors import ToolNotFoundError, ToolValidationError
from repositories.employee_chemistry_repository import context_key, pair_key
from services import virtual_shift_service as vs_module

BRANCH_ID = 1
BRANCH_CITY = "Tel Aviv"


# ---------------------------------------------------------------------------
# employee_tools
# ---------------------------------------------------------------------------

def test_get_employee_returns_employee_and_twin(employee_repo, digital_twin_repo):
    employee_repo.create({
        "employee_id": 101, "full_name": "Lior Klein", "role": "shift_manager",
        "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY, "status": "active",
    })
    digital_twin_repo.create({"employee_id": 101, "overall_twin_score": 85.0, "profile_confidence": 0.9})

    result = employee_tools.get_employee(101, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)

    assert result["employee"]["full_name"] == "Lior Klein"
    assert result["digital_twin"]["overall_twin_score"] == 85.0


def test_get_employee_unknown_id_raises_not_found(employee_repo, digital_twin_repo):
    with pytest.raises(ToolNotFoundError):
        employee_tools.get_employee(9999, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)


def test_get_employee_non_integer_id_raises_validation_error(employee_repo, digital_twin_repo):
    with pytest.raises(ToolValidationError):
        employee_tools.get_employee("not-an-id", employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)


def test_compare_employees_returns_both(employee_repo, digital_twin_repo):
    for eid, name in [(101, "Lior Klein"), (104, "Hila Azulay")]:
        employee_repo.create({"employee_id": eid, "full_name": name, "role": "employee", "status": "active"})
        digital_twin_repo.create({"employee_id": eid, "overall_twin_score": 70.0})

    result = employee_tools.compare_employees([101, 104], employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)

    assert len(result["employees"]) == 2
    assert {e["employee"]["employee_id"] for e in result["employees"]} == {101, 104}


def test_compare_employees_requires_at_least_two_ids(employee_repo, digital_twin_repo):
    with pytest.raises(ToolValidationError):
        employee_tools.compare_employees([101], employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)


def test_list_employees_for_ranking_filters_active_and_branch(employee_repo, digital_twin_repo):
    employee_repo.create({"employee_id": 101, "full_name": "A", "role": "employee", "branch_id": 1, "status": "active"})
    employee_repo.create({"employee_id": 102, "full_name": "B", "role": "employee", "branch_id": 2, "status": "active"})
    employee_repo.create({"employee_id": 103, "full_name": "C", "role": "employee", "branch_id": 1, "status": "inactive"})
    digital_twin_repo.create({"employee_id": 101, "overall_twin_score": 90.0})
    digital_twin_repo.create({"employee_id": 102, "overall_twin_score": 80.0})

    result = employee_tools.list_employees_for_ranking(branch_id=1, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)

    ids = [e["employee"]["employee_id"] for e in result["employees"]]
    assert ids == [101]  # branch-1 + active only


def test_get_employee_chemistry_found(chemistry_repo):
    chemistry_repo.create({
        "pair_key": pair_key(101, 104), "context_key": context_key(BRANCH_CITY, "Monday"),
        "employee_a": 101, "employee_b": 104, "branch_city": BRANCH_CITY, "weekday": "Monday",
        "shifts_together": 3, "total_sales_ils": 3000.0, "total_profit_ils": 1800.0,
        "cash_issues": 0, "chemistry_score": 42.5,
    })

    result = employee_tools.get_employee_chemistry(101, 104, chemistry_repo=chemistry_repo)

    assert result["found"] is True
    assert result["contexts"][0]["chemistry_score"] == 42.5


def test_get_employee_chemistry_not_found_returns_empty_not_error(chemistry_repo):
    result = employee_tools.get_employee_chemistry(101, 999, chemistry_repo=chemistry_repo)
    assert result["found"] is False
    assert result["contexts"] == []


def test_list_top_employee_chemistry_pairs_sorted_by_score(chemistry_repo):
    chemistry_repo.create({
        "pair_key": pair_key(101, 104), "context_key": context_key("Tel Aviv", "Monday"),
        "employee_a": 101, "employee_b": 104, "branch_city": "Tel Aviv", "weekday": "Monday",
        "shifts_together": 2, "total_sales_ils": 2000.0, "total_profit_ils": 1200.0,
        "cash_issues": 0, "chemistry_score": 10.0,
    })
    chemistry_repo.create({
        "pair_key": pair_key(104, 106), "context_key": context_key("Tel Aviv", "Monday"),
        "employee_a": 104, "employee_b": 106, "branch_city": "Tel Aviv", "weekday": "Monday",
        "shifts_together": 3, "total_sales_ils": 3000.0, "total_profit_ils": 1800.0,
        "cash_issues": 0, "chemistry_score": 50.0,
    })

    result = employee_tools.list_top_employee_chemistry_pairs(chemistry_repo=chemistry_repo)

    assert result["total_candidates"] == 2
    assert [p["chemistry_score"] for p in result["pairs"]] == [50.0, 10.0]


def test_list_top_employee_chemistry_pairs_filters_by_branch_city(chemistry_repo):
    chemistry_repo.create({
        "pair_key": pair_key(101, 104), "context_key": context_key("Tel Aviv", "Monday"),
        "employee_a": 101, "employee_b": 104, "branch_city": "Tel Aviv", "weekday": "Monday",
        "shifts_together": 2, "total_sales_ils": 2000.0, "total_profit_ils": 1200.0,
        "cash_issues": 0, "chemistry_score": 10.0,
    })
    chemistry_repo.create({
        "pair_key": pair_key(104, 106), "context_key": context_key("Jerusalem", "Monday"),
        "employee_a": 104, "employee_b": 106, "branch_city": "Jerusalem", "weekday": "Monday",
        "shifts_together": 3, "total_sales_ils": 3000.0, "total_profit_ils": 1800.0,
        "cash_issues": 0, "chemistry_score": 50.0,
    })

    result = employee_tools.list_top_employee_chemistry_pairs(branch_city="Jerusalem", chemistry_repo=chemistry_repo)

    assert result["total_candidates"] == 1
    assert result["pairs"][0]["branch_city"] == "Jerusalem"


# ---------------------------------------------------------------------------
# business_tools
# ---------------------------------------------------------------------------

def test_branch_summary_returns_platform_overview_and_flags_not_branch_scoped(
    employee_repo, digital_twin_repo, weekly_schedule_recommendation_repo,
    shift_simulation_repo, shift_submission_batch_repo, import_batch_repo,
):
    result = business_tools.branch_summary(
        branch_id=1, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
        schedule_repo=weekly_schedule_recommendation_repo, simulation_repo=shift_simulation_repo,
        submission_batch_repo=shift_submission_batch_repo, import_batch_repo=import_batch_repo,
    )
    assert "overview" in result
    assert result["branch_scoped"] is False
    assert "no per-branch breakdown" in result["note"]


def test_workforce_health_returns_intelligence_summary(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    result = business_tools.workforce_health(
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
        import_batch_repo=import_batch_repo, scoring_config_repo=scoring_config_repo,
    )
    assert "workforce_intelligence" in result


def test_staffing_warnings_no_schedule_yet_returns_not_found(weekly_scheduling_cycle_repo, weekly_schedule_recommendation_repo):
    result = business_tools.staffing_warnings(
        branch_id=1, week_start="2026-08-03",
        cycle_repo=weekly_scheduling_cycle_repo, schedule_repo=weekly_schedule_recommendation_repo,
    )
    assert result["found"] is False


# ---------------------------------------------------------------------------
# planning_tools -- reuses the real Planning Engine end to end
# ---------------------------------------------------------------------------

def _next_monday():
    today = date.today()
    days_ahead = (0 - today.weekday()) % 7
    return today + timedelta(days=days_ahead or 7)


WEEK_START = _next_monday()
WEEK_DATES = [WEEK_START + timedelta(days=i) for i in range(7)]


# Differentiated employees (mirrors test_weekly_scheduling_service.py's
# proven pattern) -- with only interchangeable employees, Optimal Balanced
# and Financial Balanced produce byte-identical schedules and one gets
# dropped by the engine's own de-duplication, so real divergence needs at
# least one standout-sales and one standout-reliability profile.
GENERATED_SCHEDULE_EMPLOYEES = [
    (9201, "Sales Star", {"sales_readiness_score": 98.0, "reliability_score": 45.0}),
    (9202, "Reliable Rae", {"sales_readiness_score": 45.0, "reliability_score": 98.0}),
    (9203, "Balanced Bo", {}),
    (9204, "Balanced Cy", {}),
]


@pytest.fixture
def no_historical_data(monkeypatch):
    """Same hermetic pattern test_weekly_scheduling_service.py uses -- no
    real shift/sales history for synthetic test employee IDs, so the engine
    falls back to its documented zero-history defaults instead of making a
    real S3 call.
    """
    def fake_load_data(data_dir=None):
        empty = pd.DataFrame(columns=[
            "shift_id", "date", "weekday", "shift_type", "branch_id", "branch_city",
            "employee_id", "employee_name", "hours_worked",
        ])
        employees_df = pd.DataFrame([
            {"employee_id": eid, "full_name": name, "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY}
            for eid, name, _ in GENERATED_SCHEDULE_EMPLOYEES
        ])
        branches_df = pd.DataFrame([{"branch_id": BRANCH_ID, "city": BRANCH_CITY}])
        return employees_df, branches_df, empty, pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    monkeypatch.setattr(vs_module.business_analysis_tools, "load_data", fake_load_data)


@pytest.fixture
def generated_schedule(
    no_historical_data, employee_repo, digital_twin_repo, weekly_shift_submission_repo,
    shift_submission_batch_repo, weekly_scheduling_cycle_repo, weekly_schedule_recommendation_repo,
    sequence_repo,
):
    base_twin = {
        "sales_readiness_score": 70.0, "customer_service_score": 70.0, "reliability_score": 70.0,
        "teamwork_score": 70.0, "initiative_score": 70.0, "availability_score": 70.0,
        "retention_intent_score": 70.0, "physical_readiness_score": 70.0,
        "overall_twin_score": 70.0, "profile_confidence": 0.8, "completed_shifts_total": 10, "twin_version": 1,
    }
    employee_ids = [eid for eid, _, _ in GENERATED_SCHEDULE_EMPLOYEES]
    for eid, name, twin_overrides in GENERATED_SCHEDULE_EMPLOYEES:
        employee_repo.create({
            "employee_id": eid, "full_name": name, "role": "employee",
            "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY, "status": "active",
        })
        digital_twin_repo.create({"employee_id": eid, **base_twin, **twin_overrides})

    batch = shift_submission_batch_repo.create({"batch_id": "agent-tools-batch"})
    for week_date in WEEK_DATES:
        for shift_type in ("Morning", "Evening"):
            for eid in employee_ids:
                weekly_shift_submission_repo.create({
                    "employee_id": eid, "date": week_date.isoformat(), "shift_type": shift_type,
                    "available": True, "batch_id": batch["batch_id"],
                })
    shift_submission_batch_repo.confirm(batch["batch_id"])

    return planning_tools.generate_schedule(
        BRANCH_ID, batch["batch_id"], staffing_requirements={"Morning": 2, "Evening": 2},
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, submission_repo=weekly_shift_submission_repo,
        batch_repo=shift_submission_batch_repo, cycle_repo=weekly_scheduling_cycle_repo,
        schedule_repo=weekly_schedule_recommendation_repo, sequence_repo=sequence_repo,
    )


def test_generate_schedule_returns_two_alternatives(generated_schedule):
    assert len(generated_schedule["schedules"]) == 2
    labels = {s["label"] for s in generated_schedule["schedules"]}
    assert labels == {"Optimal Balanced", "Financial Balanced"}


def test_explain_schedule_returns_full_detail(generated_schedule, weekly_schedule_recommendation_repo):
    schedule_id = generated_schedule["schedules"][0]["schedule_id"]
    result = planning_tools.explain_schedule(schedule_id, schedule_repo=weekly_schedule_recommendation_repo)
    assert result["schedule"]["schedule_id"] == schedule_id


def test_explain_schedule_unknown_id_raises_not_found(weekly_schedule_recommendation_repo):
    with pytest.raises(ToolNotFoundError):
        planning_tools.explain_schedule("sched-missing", schedule_repo=weekly_schedule_recommendation_repo)


def test_compare_alternatives_flags_same_cycle(generated_schedule, weekly_schedule_recommendation_repo):
    schedule_a, schedule_b = generated_schedule["schedules"][0], generated_schedule["schedules"][1]
    result = planning_tools.compare_alternatives(
        schedule_a["schedule_id"], schedule_b["schedule_id"], schedule_repo=weekly_schedule_recommendation_repo,
    )
    assert result["same_scheduling_cycle"] is True


def test_get_cycle_with_schedules_returns_both(generated_schedule, weekly_scheduling_cycle_repo, weekly_schedule_recommendation_repo):
    cycle_id = generated_schedule["scheduling_cycle"]["scheduling_cycle_id"]
    result = planning_tools.get_cycle_with_schedules(
        cycle_id, cycle_repo=weekly_scheduling_cycle_repo, schedule_repo=weekly_schedule_recommendation_repo,
    )
    assert len(result["schedules"]) == 2


def test_run_simulation_from_generated_schedule(
    generated_schedule, employee_repo, digital_twin_repo, weekly_shift_submission_repo,
    shift_submission_batch_repo, weekly_schedule_recommendation_repo, weekly_scheduling_cycle_repo,
    shift_simulation_repo, sequence_repo,
):
    schedule_id = generated_schedule["schedules"][0]["schedule_id"]
    result = planning_tools.run_simulation(
        schedule_id, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
        submission_repo=weekly_shift_submission_repo, batch_repo=shift_submission_batch_repo,
        schedule_repo=weekly_schedule_recommendation_repo, cycle_repo=weekly_scheduling_cycle_repo,
        simulation_repo=shift_simulation_repo, sequence_repo=sequence_repo,
    )
    assert "overall_simulation_score" in result or result.get("status") == "pending_confirmation"


def test_run_simulation_unknown_schedule_raises_not_found(weekly_schedule_recommendation_repo):
    with pytest.raises(ToolNotFoundError):
        planning_tools.run_simulation("sched-does-not-exist", schedule_repo=weekly_schedule_recommendation_repo)
