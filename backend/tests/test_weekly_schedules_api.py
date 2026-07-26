"""API tests for the weekly scheduling routes, against isolated Test*-
prefixed tables (see tests/conftest.py).
"""
from datetime import date, timedelta

import pandas as pd
import pytest

import app as app_module
from services import virtual_shift_service as vs_module
from services import weekly_scheduling_service as weekly_scheduling


def _next_monday():
    today = date.today()
    days_ahead = (0 - today.weekday()) % 7
    days_ahead = days_ahead or 7
    return today + timedelta(days=days_ahead)


WEEK_START = _next_monday()
WEEK_DATES = [WEEK_START + timedelta(days=i) for i in range(7)]

BASE_TWIN = {
    "sales_readiness_score": 70.0, "customer_service_score": 70.0,
    "reliability_score": 70.0, "teamwork_score": 70.0, "initiative_score": 70.0,
    "availability_score": 70.0, "retention_intent_score": 70.0, "physical_readiness_score": 70.0,
    "overall_twin_score": 70.0, "profile_confidence": 0.8, "completed_shifts_total": 10,
    "twin_version": 1,
}


@pytest.fixture
def client(
    employee_repo, digital_twin_repo, weekly_shift_submission_repo, shift_submission_batch_repo,
    weekly_scheduling_cycle_repo, weekly_schedule_recommendation_repo, sequence_repo, monkeypatch,
):
    monkeypatch.setattr(weekly_scheduling, "EmployeeRepository", lambda: employee_repo)
    monkeypatch.setattr(weekly_scheduling, "DigitalTwinRepository", lambda: digital_twin_repo)
    monkeypatch.setattr(weekly_scheduling, "WeeklyShiftSubmissionRepository", lambda: weekly_shift_submission_repo)
    monkeypatch.setattr(weekly_scheduling, "ShiftSubmissionBatchRepository", lambda: shift_submission_batch_repo)
    monkeypatch.setattr(weekly_scheduling, "WeeklySchedulingCycleRepository", lambda: weekly_scheduling_cycle_repo)
    monkeypatch.setattr(weekly_scheduling, "WeeklyScheduleRecommendationRepository", lambda: weekly_schedule_recommendation_repo)
    monkeypatch.setattr(weekly_scheduling, "SequenceRepository", lambda: sequence_repo)

    def fake_load_data(data_dir=None):
        employees = pd.DataFrame([{"employee_id": 9201, "full_name": "API Emp", "branch_id": 1, "branch_city": "Tel Aviv"}])
        branches = pd.DataFrame([{"branch_id": 1, "city": "Tel Aviv"}])
        empty = pd.DataFrame(columns=[
            "shift_id", "date", "weekday", "shift_type", "branch_id", "branch_city",
            "employee_id", "employee_name", "hours_worked",
        ])
        return employees, branches, empty, pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    monkeypatch.setattr(vs_module.business_analysis_tools, "load_data", fake_load_data)

    for eid in (9201, 9202):
        employee_repo.create({
            "employee_id": eid, "full_name": f"API Emp {eid}", "gender": "Female", "age": 28,
            "role": "employee", "branch_id": 1, "branch_city": "Tel Aviv",
            "tenure_months": 12, "status": "active",
        })
        digital_twin_repo.create({"employee_id": eid, **BASE_TWIN})

    batch = shift_submission_batch_repo.create({"batch_id": "api-batch"})
    for week_date in WEEK_DATES:
        for shift_type in ("Morning", "Evening"):
            for eid in (9201, 9202):
                weekly_shift_submission_repo.create({
                    "employee_id": eid, "date": week_date.isoformat(), "shift_type": shift_type,
                    "available": True, "batch_id": batch["batch_id"],
                })
    shift_submission_batch_repo.confirm(batch["batch_id"])

    app_module.app.testing = True
    test_client = app_module.app.test_client()
    test_client.batch_id = batch["batch_id"]
    return test_client


GENERATE_REQUEST = {"branch_id": 1, "staffing_requirements": {"Morning": 1, "Evening": 1}}


def test_generate_returns_cycle_and_schedules(client):
    res = client.post("/weekly-schedules/generate", json={**GENERATE_REQUEST, "submission_batch_id": client.batch_id})
    assert res.status_code == 200
    data = res.get_json()
    assert "scheduling_cycle" in data
    assert len(data["schedules"]) >= 1
    assert len(data["schedules"][0]["shifts"]) == 14


def test_generate_missing_batch_returns_404(client):
    res = client.post("/weekly-schedules/generate", json={**GENERATE_REQUEST, "submission_batch_id": "nope"})
    assert res.status_code == 404


def test_generate_unconfirmed_batch_returns_409(client, shift_submission_batch_repo):
    pending = shift_submission_batch_repo.create({"batch_id": "pending"})
    res = client.post("/weekly-schedules/generate", json={**GENERATE_REQUEST, "submission_batch_id": pending["batch_id"]})
    assert res.status_code == 409


def test_generate_invalid_branch_returns_400(client):
    res = client.post("/weekly-schedules/generate", json={**GENERATE_REQUEST, "submission_batch_id": client.batch_id, "branch_id": 999})
    assert res.status_code == 400


def test_list_cycles(client):
    client.post("/weekly-schedules/generate", json={**GENERATE_REQUEST, "submission_batch_id": client.batch_id})
    res = client.get("/weekly-schedules/cycles")
    assert res.status_code == 200
    assert len(res.get_json()["scheduling_cycles"]) == 1


def test_get_cycle_with_schedules(client):
    gen = client.post("/weekly-schedules/generate", json={**GENERATE_REQUEST, "submission_batch_id": client.batch_id})
    cycle_id = gen.get_json()["scheduling_cycle"]["scheduling_cycle_id"]

    res = client.get(f"/weekly-schedules/cycles/{cycle_id}")
    assert res.status_code == 200
    assert res.get_json()["scheduling_cycle"]["scheduling_cycle_id"] == cycle_id


def test_get_unknown_cycle_returns_404(client):
    res = client.get("/weekly-schedules/cycles/does-not-exist")
    assert res.status_code == 404


def test_get_schedule(client):
    gen = client.post("/weekly-schedules/generate", json={**GENERATE_REQUEST, "submission_batch_id": client.batch_id})
    schedule_id = gen.get_json()["schedules"][0]["schedule_id"]

    res = client.get(f"/weekly-schedules/{schedule_id}")
    assert res.status_code == 200
    assert res.get_json()["schedule_id"] == schedule_id


def test_get_unknown_schedule_returns_404(client):
    res = client.get("/weekly-schedules/does-not-exist")
    assert res.status_code == 404


def test_select_schedule(client):
    gen = client.post("/weekly-schedules/generate", json={**GENERATE_REQUEST, "submission_batch_id": client.batch_id})
    schedule_id = gen.get_json()["schedules"][0]["schedule_id"]

    res = client.post(f"/weekly-schedules/{schedule_id}/select", json={"selected_by": "Manager X"})
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "selected"
    assert data["selected_by"] == "Manager X"


def test_select_unknown_schedule_returns_404(client):
    res = client.post("/weekly-schedules/does-not-exist/select", json={})
    assert res.status_code == 404


def test_export_csv(client):
    gen = client.post("/weekly-schedules/generate", json={**GENERATE_REQUEST, "submission_batch_id": client.batch_id})
    schedule_id = gen.get_json()["schedules"][0]["schedule_id"]

    res = client.get(f"/weekly-schedules/{schedule_id}/export")
    assert res.status_code == 200
    assert res.content_type.startswith("text/csv")
    assert "attachment" in res.headers.get("Content-Disposition", "")
    body = res.get_data(as_text=True)
    assert body.splitlines()[0].startswith("shift_id,date,weekday,shift_type,branch_id,branch_city")


def test_export_json(client):
    gen = client.post("/weekly-schedules/generate", json={**GENERATE_REQUEST, "submission_batch_id": client.batch_id})
    schedule_id = gen.get_json()["schedules"][0]["schedule_id"]

    res = client.get(f"/weekly-schedules/{schedule_id}/export?format=json")
    assert res.status_code == 200
    assert res.get_json()["schedule_id"] == schedule_id


def test_export_unknown_schedule_returns_404(client):
    res = client.get("/weekly-schedules/does-not-exist/export")
    assert res.status_code == 404
