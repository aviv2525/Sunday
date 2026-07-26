"""API tests for the Virtual Shift Simulation routes, against isolated
Test*-prefixed tables (see tests/conftest.py).
"""
import csv
import io
from datetime import date, timedelta

import pandas as pd
import pytest

import app as app_module
from services import virtual_shift_service as vs_module
from services import virtual_shift_simulation_service as shift_simulation

FUTURE_DATE = (date.today() + timedelta(days=7)).isoformat()
FUTURE_WEEKDAY = (date.today() + timedelta(days=7)).strftime("%A")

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


def _row(shift_id, emp_id, shift_type="Morning", hours=8, name=None):
    return {
        "shift_id": shift_id, "date": FUTURE_DATE, "weekday": FUTURE_WEEKDAY, "shift_type": shift_type,
        "branch_id": 1, "branch_city": "Tel Aviv", "employee_id": emp_id,
        "employee_name": name or f"API Emp {emp_id}", "hours_worked": hours,
    }


@pytest.fixture
def client(
    employee_repo, digital_twin_repo, weekly_shift_submission_repo, shift_submission_batch_repo,
    weekly_schedule_recommendation_repo, shift_simulation_repo, sequence_repo, monkeypatch,
):
    monkeypatch.setattr(shift_simulation, "EmployeeRepository", lambda: employee_repo)
    monkeypatch.setattr(shift_simulation, "DigitalTwinRepository", lambda: digital_twin_repo)
    monkeypatch.setattr(shift_simulation, "WeeklyShiftSubmissionRepository", lambda: weekly_shift_submission_repo)
    monkeypatch.setattr(shift_simulation, "ShiftSubmissionBatchRepository", lambda: shift_submission_batch_repo)
    monkeypatch.setattr(shift_simulation, "WeeklyScheduleRecommendationRepository", lambda: weekly_schedule_recommendation_repo)
    monkeypatch.setattr(shift_simulation, "ShiftSimulationRepository", lambda: shift_simulation_repo)
    monkeypatch.setattr(shift_simulation, "SequenceRepository", lambda: sequence_repo)

    def fake_load_data(data_dir=None):
        employees = pd.DataFrame([{"employee_id": 9401, "full_name": "API Sim Employee", "branch_id": 1, "branch_city": "Tel Aviv"}])
        branches = pd.DataFrame([{"branch_id": 1, "city": "Tel Aviv"}])
        empty = pd.DataFrame(columns=CSV_COLUMNS)
        return employees, branches, empty, pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    monkeypatch.setattr(vs_module.business_analysis_tools, "load_data", fake_load_data)

    employee_repo.create({
        "employee_id": 9401, "full_name": "API Sim Employee", "gender": "Female", "age": 28,
        "role": "employee", "branch_id": 1, "branch_city": "Tel Aviv",
        "tenure_months": 12, "status": "active",
    })
    digital_twin_repo.create({"employee_id": 9401, **BASE_TWIN})

    app_module.app.testing = True
    return app_module.app.test_client()


def _upload(client, file_bytes, filename="shifts.csv"):
    return client.post(
        "/virtual-shift-simulation/run",
        data={"file": (io.BytesIO(file_bytes), filename)},
        content_type="multipart/form-data",
    )


def test_no_file_returns_400(client):
    res = client.post("/virtual-shift-simulation/run", data={}, content_type="multipart/form-data")
    assert res.status_code == 400


def test_valid_upload_completes_immediately(client):
    res = _upload(client, _csv_bytes([_row(1, 9401)]))
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "completed"
    assert "overall_simulation_score" in data


def test_upload_with_no_valid_rows_returns_400(client):
    res = _upload(client, _csv_bytes([_row(1, 9401, shift_type="INVALID")]))
    assert res.status_code == 400
    assert res.get_json()["status"] == "rejected"


def test_upload_with_conflict_returns_pending(client, shift_submission_batch_repo, weekly_shift_submission_repo):
    batch = shift_submission_batch_repo.create({"batch_id": "b1"})
    weekly_shift_submission_repo.create({
        "employee_id": 9401, "date": FUTURE_DATE, "shift_type": "Morning",
        "available": False, "batch_id": batch["batch_id"],
    })
    shift_submission_batch_repo.confirm(batch["batch_id"])

    res = _upload(client, _csv_bytes([_row(1, 9401)]))
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "pending_confirmation"
    assert len(data["availability_conflicts"]) == 1


def test_get_simulation(client):
    upload_res = _upload(client, _csv_bytes([_row(1, 9401)]))
    simulation_id = upload_res.get_json()["simulation_id"]

    res = client.get(f"/virtual-shift-simulation/{simulation_id}")
    assert res.status_code == 200
    assert res.get_json()["simulation_id"] == simulation_id


def test_get_unknown_simulation_returns_404(client):
    res = client.get("/virtual-shift-simulation/does-not-exist")
    assert res.status_code == 404


def test_list_simulations(client):
    _upload(client, _csv_bytes([_row(1, 9401)]))
    res = client.get("/virtual-shift-simulation")
    assert res.status_code == 200
    assert len(res.get_json()["simulations"]) == 1


def test_resolve_full_approval_via_api(client, shift_submission_batch_repo, weekly_shift_submission_repo):
    batch = shift_submission_batch_repo.create({"batch_id": "b1"})
    weekly_shift_submission_repo.create({
        "employee_id": 9401, "date": FUTURE_DATE, "shift_type": "Morning",
        "available": False, "batch_id": batch["batch_id"],
    })
    shift_submission_batch_repo.confirm(batch["batch_id"])

    upload_res = _upload(client, _csv_bytes([_row(1, 9401)]))
    data = upload_res.get_json()
    conflict_id = data["availability_conflicts"][0]["conflict_id"]

    resolve_res = client.post(
        f"/virtual-shift-simulation/{data['simulation_id']}/resolve",
        json={"approve_conflict_ids": [conflict_id]},
    )
    assert resolve_res.status_code == 200
    assert resolve_res.get_json()["status"] == "completed"


def test_resolve_cancel_via_api(client, shift_submission_batch_repo, weekly_shift_submission_repo):
    batch = shift_submission_batch_repo.create({"batch_id": "b1"})
    weekly_shift_submission_repo.create({
        "employee_id": 9401, "date": FUTURE_DATE, "shift_type": "Morning",
        "available": False, "batch_id": batch["batch_id"],
    })
    shift_submission_batch_repo.confirm(batch["batch_id"])

    upload_res = _upload(client, _csv_bytes([_row(1, 9401)]))
    simulation_id = upload_res.get_json()["simulation_id"]

    resolve_res = client.post(f"/virtual-shift-simulation/{simulation_id}/resolve", json={"cancel": True})
    assert resolve_res.status_code == 200
    assert resolve_res.get_json()["status"] == "cancelled"


def test_resolve_unknown_simulation_returns_404(client):
    res = client.post("/virtual-shift-simulation/does-not-exist/resolve", json={"cancel": True})
    assert res.status_code == 404


def test_resolve_already_completed_returns_409(client):
    upload_res = _upload(client, _csv_bytes([_row(1, 9401)]))
    simulation_id = upload_res.get_json()["simulation_id"]

    res = client.post(f"/virtual-shift-simulation/{simulation_id}/resolve", json={"cancel": True})
    assert res.status_code == 409


def test_run_from_unknown_schedule_returns_404(client):
    res = client.post("/virtual-shift-simulation/run-from-schedule/does-not-exist", json={})
    assert res.status_code == 404


def test_run_from_schedule_via_api(client, weekly_schedule_recommendation_repo):
    weekly_schedule_recommendation_repo.create({
        "schedule_id": "sched-9101",
        "scheduling_cycle_id": "cycle-9101",
        "week_start": FUTURE_DATE,
        "week_end": FUTURE_DATE,
        "branch_id": 1,
        "branch_city": "Tel Aviv",
        "shifts": [{
            "date": FUTURE_DATE, "day_of_week": FUTURE_WEEKDAY, "shift_type": "Morning",
            "required_employee_count": 1,
            "assigned_employees": [{"employee_id": 9401, "full_name": "API Sim Employee"}],
        }],
    })

    res = client.post("/virtual-shift-simulation/run-from-schedule/sched-9101", json={})
    assert res.status_code == 200
    data = res.get_json()
    assert data["source"] == "schedule_export"
    assert data["status"] == "completed"


def test_upload_unknown_employee_returns_needs_correction(client):
    res = _upload(client, _csv_bytes([_row(1, 9999, name="Ghost Person")]))
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "needs_correction"
    assert len(data["unknown_employee_errors"]) == 1


def test_upload_unknown_employee_with_similar_name_suggests_correction(client):
    res = _upload(client, _csv_bytes([_row(1, 9998, name="API Sim Employe")]))  # close to "API Sim Employee"
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "needs_correction"
    issue = data["unknown_employee_errors"][0]
    assert issue["suggested_employee_id"] == 9401
    assert "Did you mean" in issue["message"]


def test_apply_corrections_accept_all_via_api(client):
    upload_res = _upload(client, _csv_bytes([_row(1, 9998, name="API Sim Employe")]))
    simulation_id = upload_res.get_json()["simulation_id"]

    res = client.post(
        f"/virtual-shift-simulation/{simulation_id}/apply-corrections",
        json={"accept_all_suggestions": True},
    )
    assert res.status_code == 200
    assert res.get_json()["status"] == "completed"


def test_apply_corrections_cancel_via_api(client):
    upload_res = _upload(client, _csv_bytes([_row(1, 9999, name="Ghost Person")]))
    simulation_id = upload_res.get_json()["simulation_id"]

    res = client.post(f"/virtual-shift-simulation/{simulation_id}/apply-corrections", json={"cancel": True})
    assert res.status_code == 200
    assert res.get_json()["status"] == "cancelled"


def test_apply_corrections_unknown_simulation_returns_404(client):
    res = client.post("/virtual-shift-simulation/does-not-exist/apply-corrections", json={"cancel": True})
    assert res.status_code == 404


def test_apply_corrections_on_completed_simulation_returns_409(client):
    upload_res = _upload(client, _csv_bytes([_row(1, 9401)]))
    simulation_id = upload_res.get_json()["simulation_id"]

    res = client.post(f"/virtual-shift-simulation/{simulation_id}/apply-corrections", json={"cancel": True})
    assert res.status_code == 409
