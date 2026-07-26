"""Tests for the workforce intelligence aggregation, against isolated
Test*-prefixed tables (see tests/conftest.py). Never touches real dev data.
"""
from datetime import date, timedelta

import pytest

from services import workforce_intelligence_service as svc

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
    "overall_twin_score": 60.0, "profile_confidence": 0.6, "completed_shifts_total": 5,
    "twin_version": 1, "last_updated": date.today().isoformat(),
}


def _make_employee(employee_repo, employee_id, name, status="active"):
    employee_repo.create({
        "employee_id": employee_id, "full_name": name, "gender": "Female", "age": 28,
        "role": "employee", "branch_id": 1, "branch_city": "Tel Aviv",
        "tenure_months": 12, "status": status,
    })


def _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    return svc.get_workforce_intelligence(
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
        import_batch_repo=import_batch_repo, scoring_config_repo=scoring_config_repo,
    )


def test_empty_state_no_data(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["summary"]["total_employees"] == 0
    assert result["summary"]["active_digital_twins"] == 0
    assert result["summary"]["average_twin_confidence"] is None
    assert result["highest_confidence_twin"] is None
    assert result["lowest_confidence_twin"] is None
    assert result["top_improving_employees"] == []
    assert result["declining_employees"] == []
    assert result["trend_data_available"] is False


def test_basic_counts(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    _make_employee(employee_repo, 8001, "Active One")
    _make_employee(employee_repo, 8002, "Active Two")
    _make_employee(employee_repo, 8003, "Inactive One", status="inactive")
    digital_twin_repo.create({"employee_id": 8001, **BASE_TWIN})
    digital_twin_repo.create({"employee_id": 8002, **BASE_TWIN})
    digital_twin_repo.create({"employee_id": 8003, **BASE_TWIN})

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["summary"]["total_employees"] == 3
    # inactive employee's twin excluded from "active" twin count
    assert result["summary"]["active_digital_twins"] == 2


def test_average_confidence(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    _make_employee(employee_repo, 8001, "A")
    _make_employee(employee_repo, 8002, "B")
    digital_twin_repo.create({"employee_id": 8001, **BASE_TWIN, "profile_confidence": 0.4})
    digital_twin_repo.create({"employee_id": 8002, **BASE_TWIN, "profile_confidence": 0.8})

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["summary"]["average_twin_confidence"] == 0.6


def test_employees_pending_onboarding_counted(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    _make_employee(employee_repo, 8001, "Pending One", status="pending")
    _make_employee(employee_repo, 8002, "Active One", status="active")
    digital_twin_repo.create({"employee_id": 8002, **BASE_TWIN})

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["summary"]["employees_pending_onboarding"] == 1


def test_requiring_attention_low_confidence(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    _make_employee(employee_repo, 8001, "Shaky")
    digital_twin_repo.create({"employee_id": 8001, **BASE_TWIN, "profile_confidence": 0.35})

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["summary"]["employees_requiring_attention"] == 1
    assert result["requiring_attention"][0]["employee_id"] == 8001


def test_requiring_attention_low_reliability(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    _make_employee(employee_repo, 8001, "Unreliable")
    digital_twin_repo.create({"employee_id": 8001, **BASE_TWIN, "profile_confidence": 0.9, "reliability_score": 30.0})

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["summary"]["employees_requiring_attention"] == 1


def test_no_attention_for_healthy_employee(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    _make_employee(employee_repo, 8001, "Healthy")
    digital_twin_repo.create({"employee_id": 8001, **BASE_TWIN, "profile_confidence": 0.9, "reliability_score": 90.0})

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["summary"]["employees_requiring_attention"] == 0


def test_highest_and_lowest_confidence(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    _make_employee(employee_repo, 8001, "Low Conf")
    _make_employee(employee_repo, 8002, "High Conf")
    digital_twin_repo.create({"employee_id": 8001, **BASE_TWIN, "profile_confidence": 0.35})
    digital_twin_repo.create({"employee_id": 8002, **BASE_TWIN, "profile_confidence": 0.95})

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["highest_confidence_twin"]["employee_id"] == 8002
    assert result["lowest_confidence_twin"]["employee_id"] == 8001


def test_updated_this_week(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    _make_employee(employee_repo, 8001, "Recent")
    _make_employee(employee_repo, 8002, "Stale")
    digital_twin_repo.create({"employee_id": 8001, **BASE_TWIN, "last_updated": date.today().isoformat()})
    digital_twin_repo.create({
        "employee_id": 8002, **BASE_TWIN,
        "last_updated": (date.today() - timedelta(days=30)).isoformat(),
    })

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["summary"]["employees_updated_this_week"] == 1


def test_no_trend_without_baseline_fields(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    _make_employee(employee_repo, 8001, "Never Recalculated")
    digital_twin_repo.create({"employee_id": 8001, **BASE_TWIN})  # no baseline_* fields
    scoring_config_repo.create_initial(FULL_SCORING_CONFIG)

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["top_improving_employees"] == []
    assert result["declining_employees"] == []
    assert result["category_health_changes"] == []
    assert result["trend_data_available"] is False


def test_improving_employee_detected(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    scoring_config_repo.create_initial(FULL_SCORING_CONFIG)
    _make_employee(employee_repo, 8001, "Improved Employee")
    digital_twin_repo.create({
        "employee_id": 8001, **BASE_TWIN,
        "baseline_sales_readiness_score": 60.0,
        "sales_readiness_score": 90.0,  # improved a lot
        "overall_twin_score": 65.0,  # reflects the improvement in overall
    })

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["trend_data_available"] is True
    assert len(result["top_improving_employees"]) == 1
    assert result["top_improving_employees"][0]["employee_id"] == 8001
    assert result["top_improving_employees"][0]["delta"] > 0


def test_declining_employee_detected(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    scoring_config_repo.create_initial(FULL_SCORING_CONFIG)
    _make_employee(employee_repo, 8001, "Declined Employee")
    digital_twin_repo.create({
        "employee_id": 8001, **BASE_TWIN,
        "baseline_reliability_score": 90.0,
        "reliability_score": 40.0,  # declined a lot
        "overall_twin_score": 50.0,
    })

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert len(result["declining_employees"]) == 1
    assert result["declining_employees"][0]["employee_id"] == 8001
    assert result["declining_employees"][0]["delta"] < 0


def test_category_health_change_reported(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    scoring_config_repo.create_initial(FULL_SCORING_CONFIG)
    _make_employee(employee_repo, 8001, "Changed Employee")
    digital_twin_repo.create({
        "employee_id": 8001, **BASE_TWIN,
        "baseline_reliability_score": 82.8,
        "reliability_score": 71.51,  # matches the real Step 8 verification delta
    })

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    changes = [c for c in result["category_health_changes"] if c["category"] == "reliability"]
    assert len(changes) == 1
    assert changes[0]["direction"] == "declined"


def test_small_category_delta_not_reported_as_change(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    scoring_config_repo.create_initial(FULL_SCORING_CONFIG)
    _make_employee(employee_repo, 8001, "Barely Changed")
    digital_twin_repo.create({
        "employee_id": 8001, **BASE_TWIN,
        "baseline_reliability_score": 70.0,
        "reliability_score": 71.0,  # 1-point delta, below CATEGORY_CHANGE_THRESHOLD
    })

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert result["category_health_changes"] == []


def test_recent_weekly_imports_included(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo):
    import_batch_repo.create({"batch_id": "b1", "rows_processed": 10, "employees_affected": 3})

    result = _call(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo)
    assert len(result["recent_weekly_imports"]) == 1
    assert result["recent_weekly_imports"][0]["batch_id"] == "b1"
