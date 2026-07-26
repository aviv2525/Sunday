"""Tests for services/platform_overview_service.py, against isolated
Test*-prefixed DynamoDB tables (see tests/conftest.py). The real S3 client
is monkeypatched so these tests never make a real network call.
"""
import pytest

from services import platform_overview_service as svc

BASE_TWIN = {
    "sales_readiness_score": 70.0, "customer_service_score": 70.0, "reliability_score": 70.0,
    "teamwork_score": 70.0, "initiative_score": 70.0, "availability_score": 70.0,
    "retention_intent_score": 70.0, "physical_readiness_score": 70.0,
    "overall_twin_score": 70.0, "profile_confidence": 0.8, "twin_version": 1,
}


@pytest.fixture
def repos(employee_repo, digital_twin_repo, weekly_schedule_recommendation_repo, shift_simulation_repo, shift_submission_batch_repo, import_batch_repo):
    return {
        "employee_repo": employee_repo, "digital_twin_repo": digital_twin_repo,
        "schedule_repo": weekly_schedule_recommendation_repo, "simulation_repo": shift_simulation_repo,
        "submission_batch_repo": shift_submission_batch_repo, "import_batch_repo": import_batch_repo,
    }


@pytest.fixture
def s3_connected(monkeypatch):
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", lambda **kwargs: {"Contents": []})


@pytest.fixture
def s3_disconnected(monkeypatch):
    def _raise(**kwargs):
        raise RuntimeError("simulated network failure")
    monkeypatch.setattr(svc.s3_client, "list_objects_v2", _raise)


def test_empty_state_reports_zero_not_fabricated(repos, s3_connected):
    result = svc.get_platform_overview(**repos)

    assert result["kpis"]["active_employees"] == 0
    assert result["kpis"]["weekly_schedules_generated"] == 0
    assert result["kpis"]["simulations_run"] == 0
    assert result["kpis"]["predicted_weekly_sales_ils"] is None
    assert result["kpis"]["predicted_weekly_sales_source"] is None
    assert result["recent_activity"] == []


def test_active_employee_and_twin_counts(repos, s3_connected):
    repos["employee_repo"].create({
        "employee_id": 9701, "full_name": "Active One", "gender": "Female", "age": 28,
        "role": "employee", "branch_id": 1, "branch_city": "Tel Aviv", "tenure_months": 12, "status": "active",
    })
    repos["employee_repo"].create({
        "employee_id": 9702, "full_name": "Inactive One", "gender": "Male", "age": 30,
        "role": "employee", "branch_id": 1, "branch_city": "Tel Aviv", "tenure_months": 12, "status": "inactive",
    })
    repos["digital_twin_repo"].create({"employee_id": 9701, **BASE_TWIN})
    repos["digital_twin_repo"].create({"employee_id": 9702, **BASE_TWIN})

    result = svc.get_platform_overview(**repos)
    assert result["kpis"]["active_employees"] == 1
    assert result["kpis"]["active_digital_twins"] == 1


def test_predicted_sales_prefers_simulation_over_schedule(repos, s3_connected):
    repos["schedule_repo"].create({
        "schedule_id": "sched-1", "scheduling_cycle_id": "cycle-1", "status": "selected",
        "predicted_weekly_sales_ils": 1000.0, "created_at": "2026-01-01T00:00:00+00:00",
    })
    repos["simulation_repo"].create({
        "simulation_id": "sim-1", "status": "completed",
        "predicted_weekly_sales_ils": 2000.0, "created_at": "2026-01-02T00:00:00+00:00",
    })

    result = svc.get_platform_overview(**repos)
    assert result["kpis"]["predicted_weekly_sales_ils"] == 2000.0
    assert "simulation" in result["kpis"]["predicted_weekly_sales_source"]


def test_falls_back_to_schedule_when_no_simulation(repos, s3_connected):
    repos["schedule_repo"].create({
        "schedule_id": "sched-1", "scheduling_cycle_id": "cycle-1", "status": "selected",
        "predicted_weekly_sales_ils": 1500.0, "created_at": "2026-01-01T00:00:00+00:00",
    })
    result = svc.get_platform_overview(**repos)
    assert result["kpis"]["predicted_weekly_sales_ils"] == 1500.0
    assert "schedule" in result["kpis"]["predicted_weekly_sales_source"]


def test_cloud_sync_status_reflects_real_connection_state(repos, s3_disconnected):
    result = svc.get_platform_overview(**repos)
    assert result["kpis"]["cloud_sync_status"] == "disconnected"
    assert result["system_status"]["cloud"]["connected"] is False
    assert "simulated network failure" in result["system_status"]["cloud"]["detail"]


def test_recent_activity_sorted_newest_first(repos, s3_connected):
    repos["schedule_repo"].create({
        "schedule_id": "sched-old", "scheduling_cycle_id": "cycle-1",
        "created_at": "2026-01-01T00:00:00+00:00", "label": "Old",
    })
    repos["schedule_repo"].create({
        "schedule_id": "sched-new", "scheduling_cycle_id": "cycle-1",
        "created_at": "2026-06-01T00:00:00+00:00", "label": "New",
    })

    result = svc.get_platform_overview(**repos)
    schedule_events = [e for e in result["recent_activity"] if e["type"] == "schedule_generated"]
    assert schedule_events[0]["message"].startswith("Weekly schedule generated: New")
