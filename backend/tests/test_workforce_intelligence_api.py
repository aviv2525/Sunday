"""API test for GET /dashboard/workforce-intelligence, against isolated
Test*-prefixed tables (see tests/conftest.py).
"""
import pytest

import app as app_module
from services import workforce_intelligence_service as workforce_intelligence


@pytest.fixture
def client(employee_repo, digital_twin_repo, import_batch_repo, scoring_config_repo, monkeypatch):
    monkeypatch.setattr(workforce_intelligence, "EmployeeRepository", lambda: employee_repo)
    monkeypatch.setattr(workforce_intelligence, "DigitalTwinRepository", lambda: digital_twin_repo)
    monkeypatch.setattr(workforce_intelligence, "ImportBatchRepository", lambda: import_batch_repo)
    monkeypatch.setattr(workforce_intelligence, "ScoringConfigRepository", lambda: scoring_config_repo)

    employee_repo.create({
        "employee_id": 8501, "full_name": "WF API Employee", "gender": "Female", "age": 30,
        "role": "employee", "branch_id": 1, "branch_city": "Tel Aviv",
        "tenure_months": 12, "status": "active",
    })
    digital_twin_repo.create({
        "employee_id": 8501,
        "sales_readiness_score": 70.0, "customer_service_score": 70.0, "reliability_score": 70.0,
        "teamwork_score": 70.0, "initiative_score": 70.0, "availability_score": 70.0,
        "retention_intent_score": 70.0, "physical_readiness_score": 70.0,
        "overall_twin_score": 70.0, "profile_confidence": 0.7, "completed_shifts_total": 5,
        "twin_version": 1,
    })

    app_module.app.testing = True
    return app_module.app.test_client()


def test_workforce_intelligence_endpoint_returns_summary(client):
    res = client.get("/dashboard/workforce-intelligence")
    assert res.status_code == 200
    data = res.get_json()
    assert data["summary"]["total_employees"] == 1
    assert data["summary"]["active_digital_twins"] == 1
    assert "recent_weekly_imports" in data
    assert "category_health_changes" in data
