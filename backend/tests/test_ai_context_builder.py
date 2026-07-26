"""Tests for services/ai_context_builder.py against isolated Test*-prefixed
DynamoDB tables (see tests/conftest.py). Every assertion checks that the
formatted text block contains the REAL stored values -- this module must
never fabricate a number that wasn't actually read from a repository.
"""
import pytest

from services import ai_context_builder as svc
from services import platform_overview_service

BASE_TWIN = {
    "sales_readiness_score": 70.0, "customer_service_score": 70.0, "reliability_score": 30.0,
    "teamwork_score": 70.0, "initiative_score": 70.0, "availability_score": 70.0,
    "retention_intent_score": 70.0, "physical_readiness_score": 70.0,
    "overall_twin_score": 65.0, "profile_confidence": 0.3, "twin_version": 1,
}


def test_employee_context_not_found_raises_context_not_found_error(employee_repo, digital_twin_repo):
    with pytest.raises(svc.ContextNotFoundError):
        svc.build_employee_context(99999, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)


def test_employee_context_includes_real_scores_and_attention_flag(employee_repo, digital_twin_repo):
    employee_repo.create({
        "employee_id": 9801, "full_name": "Dana Cohen", "gender": "Female", "age": 25,
        "role": "employee", "branch_id": 1, "branch_city": "Haifa", "tenure_months": 6, "status": "active",
    })
    digital_twin_repo.create({"employee_id": 9801, **BASE_TWIN})

    context = svc.build_employee_context(9801, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)

    assert "Dana Cohen" in context
    assert "Haifa" in context
    assert "0.3" in context
    assert "DOES" in context  # low confidence (0.3 < 0.5) AND low reliability (30 < 50) should trip the flag


def test_employee_context_with_no_twin_says_so_explicitly(employee_repo, digital_twin_repo):
    employee_repo.create({
        "employee_id": 9802, "full_name": "No Twin Yet", "gender": "Male", "age": 22,
        "role": "employee", "branch_id": 1, "branch_city": "Haifa", "tenure_months": 0, "status": "pending",
    })
    context = svc.build_employee_context(9802, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)
    assert "No Digital Twin exists yet" in context


def test_schedule_context_not_found_raises(weekly_schedule_recommendation_repo):
    with pytest.raises(svc.ContextNotFoundError):
        svc.build_schedule_context("sched-missing", schedule_repo=weekly_schedule_recommendation_repo)


def test_schedule_context_includes_real_coverage_and_unfilled_shifts(weekly_schedule_recommendation_repo):
    weekly_schedule_recommendation_repo.create({
        "schedule_id": "sched-9001", "scheduling_cycle_id": "cycle-9001", "label": "Lowest Operational Risk",
        "status": "generated", "branch_city": "Haifa", "week_start": "2026-07-20", "week_end": "2026-07-26",
        "coverage_percentage": 53.6, "total_completed_assignments": 15, "total_required_assignments": 28,
        "overall_schedule_score": 61.2, "predicted_weekly_sales_ils": 42000.0,
        "unfilled_shifts": [
            {"date": "2026-07-22", "day_of_week": "Wednesday", "shift_type": "Evening",
             "required_employee_count": 3, "assigned_count": 1, "gap": 2},
        ],
        "risk_summary": {
            "average_operational_risk": 0.42, "understaffed_shift_count": 4, "unfilled_shift_count": 1,
            "overloaded_employee_count": 2, "zero_assigned_employee_count": 1,
        },
    })

    context = svc.build_schedule_context("sched-9001", schedule_repo=weekly_schedule_recommendation_repo)

    assert "53.6%" in context
    assert "15/28" in context
    assert "2026-07-22" in context
    assert "1/3 filled" in context


def test_cycle_context_lists_all_real_alternatives(weekly_scheduling_cycle_repo, weekly_schedule_recommendation_repo):
    weekly_scheduling_cycle_repo.create({
        "scheduling_cycle_id": "cycle-9002", "branch_city": "Tel Aviv", "week_start": "2026-07-20", "status": "generated",
    })
    weekly_schedule_recommendation_repo.create({
        "schedule_id": "sched-9002-a", "scheduling_cycle_id": "cycle-9002", "label": "Alternative A",
        "status": "generated", "coverage_percentage": 80.0, "overall_schedule_score": 75.0,
        "predicted_weekly_sales_ils": 30000.0, "risk_summary": {"average_operational_risk": 0.2},
    })
    weekly_schedule_recommendation_repo.create({
        "schedule_id": "sched-9002-b", "scheduling_cycle_id": "cycle-9002", "label": "Alternative B",
        "status": "generated", "coverage_percentage": 60.0, "overall_schedule_score": 55.0,
        "predicted_weekly_sales_ils": 25000.0, "risk_summary": {"average_operational_risk": 0.5},
    })

    context = svc.build_cycle_context("cycle-9002", cycle_repo=weekly_scheduling_cycle_repo, schedule_repo=weekly_schedule_recommendation_repo)

    assert "Alternative A" in context
    assert "Alternative B" in context
    assert "80%" in context
    assert "60%" in context


def test_simulation_context_not_completed_says_so(shift_simulation_repo):
    shift_simulation_repo.create({"simulation_id": "sim-9003", "status": "pending_conflict_review"})
    context = svc.build_simulation_context("sim-9003", simulation_repo=shift_simulation_repo)
    assert "has not completed yet" in context


def test_simulation_context_includes_real_completed_metrics(shift_simulation_repo):
    shift_simulation_repo.create({
        "simulation_id": "sim-9004", "status": "completed", "source": "uploaded_csv",
        "overall_simulation_score": 72.5, "predicted_weekly_sales_ils": 51000.0,
        "team_performance_score": 68.0, "team_chemistry_score": 74.0,
        "staffing_coverage_percentage": 91.0, "burnout_risk_score": 33.0, "high_risk_shifts": [{"a": 1}],
    })
    context = svc.build_simulation_context("sim-9004", simulation_repo=shift_simulation_repo)
    assert "72.5" in context
    assert "91%" in context
    assert "High-risk shifts: 1" in context


def test_workforce_context_lists_real_attention_flagged_employees(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    employee_repo.create({
        "employee_id": 9805, "full_name": "At Risk Employee", "gender": "Female", "age": 30,
        "role": "employee", "branch_id": 1, "branch_city": "Haifa", "tenure_months": 3, "status": "active",
    })
    digital_twin_repo.create({"employee_id": 9805, **BASE_TWIN})

    context = svc.build_workforce_context(
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
        import_batch_repo=import_batch_repo, scoring_config_repo=scoring_config_repo,
    )
    assert "At Risk Employee" in context


def test_platform_context_includes_real_kpis(monkeypatch, employee_repo, digital_twin_repo, weekly_schedule_recommendation_repo, shift_simulation_repo, shift_submission_batch_repo, import_batch_repo):
    monkeypatch.setattr(platform_overview_service.s3_client, "list_objects_v2", lambda **kwargs: {"Contents": []})
    employee_repo.create({
        "employee_id": 9806, "full_name": "Platform Employee", "gender": "Male", "age": 40,
        "role": "Manager", "branch_id": 1, "branch_city": "Haifa", "tenure_months": 24, "status": "active",
    })

    context = svc.build_platform_context(
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, schedule_repo=weekly_schedule_recommendation_repo,
        simulation_repo=shift_simulation_repo, submission_batch_repo=shift_submission_batch_repo, import_batch_repo=import_batch_repo,
    )
    assert "Active employees: 1" in context


def test_build_context_dispatches_by_type_and_requires_id_where_needed(employee_repo, digital_twin_repo):
    with pytest.raises(svc.ContextNotFoundError):
        svc.build_context("employee", context_id=None)

    employee_repo.create({
        "employee_id": 9807, "full_name": "Dispatch Test", "gender": "Female", "age": 29,
        "role": "employee", "branch_id": 1, "branch_city": "Haifa", "tenure_months": 5, "status": "active",
    })
    context = svc.build_context("employee", context_id=9807, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)
    assert "Dispatch Test" in context
