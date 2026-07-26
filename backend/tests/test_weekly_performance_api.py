"""API tests for POST /weekly-performance/import.

Uses the same Test*-prefixed tables as the service tests (see
tests/conftest.py). app.py's weekly_performance_service reference is
monkeypatched to isolated repositories for the duration of each test --
the real development tables are never touched.
"""
import csv
import io

import pytest

import app as app_module
from services import weekly_performance_service as weekly_performance

EMPLOYEE_ID = 7501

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


def _csv_bytes(rows):
    columns = [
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
def client(
    employee_repo, digital_twin_repo, shift_performance_repo, import_batch_repo,
    scoring_config_repo, monkeypatch,
):
    monkeypatch.setattr(weekly_performance, "EmployeeRepository", lambda: employee_repo)
    monkeypatch.setattr(weekly_performance, "DigitalTwinRepository", lambda: digital_twin_repo)
    monkeypatch.setattr(weekly_performance, "ShiftPerformanceRepository", lambda: shift_performance_repo)
    monkeypatch.setattr(weekly_performance, "ImportBatchRepository", lambda: import_batch_repo)
    monkeypatch.setattr(weekly_performance, "ScoringConfigRepository", lambda: scoring_config_repo)

    # app.py's own /employees... routes construct their own repositories too
    monkeypatch.setattr(app_module, "EmployeeRepository", lambda: employee_repo)
    monkeypatch.setattr(app_module, "DigitalTwinRepository", lambda: digital_twin_repo)

    employee_repo.create({
        "employee_id": EMPLOYEE_ID, "full_name": "Weekly API Test Employee",
        "gender": "Male", "age": 31, "role": "employee",
        "branch_id": 1, "branch_city": "Tel Aviv", "tenure_months": 6, "status": "active",
    })
    digital_twin_repo.create({"employee_id": EMPLOYEE_ID, **BASE_TWIN})
    scoring_config_repo.create_initial(FULL_SCORING_CONFIG)

    app_module.app.testing = True
    return app_module.app.test_client()


def _upload(client, file_bytes, filename="weekly.csv"):
    return client.post(
        "/weekly-performance/import",
        data={"file": (io.BytesIO(file_bytes), filename)},
        content_type="multipart/form-data",
    )


def test_no_file_returns_400(client):
    res = client.post("/weekly-performance/import", data={}, content_type="multipart/form-data")
    assert res.status_code == 400


def test_valid_import_returns_summary(client):
    res = _upload(client, _csv_bytes([_row(9001), _row(9002)]))
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "completed"
    assert data["rows_received"] == 2
    assert data["rows_processed"] == 2
    assert data["twins_updated"] == 1
    assert data["employees_affected"] == 1
    assert "batch_id" in data


def test_valid_import_returns_affected_ids_and_twin_summary(client):
    res = _upload(client, _csv_bytes([_row(9001)]))
    assert res.status_code == 200
    data = res.get_json()

    assert data["affected_employee_ids"] == [EMPLOYEE_ID]
    assert len(data["twin_update_summary"]) == 1
    entry = data["twin_update_summary"][0]
    assert entry["employee_id"] == EMPLOYEE_ID
    assert set(entry["before"].keys()) == {
        "sales_readiness_score", "reliability_score", "customer_service_score",
        "overall_twin_score", "profile_confidence",
    }
    assert set(entry["after"].keys()) == set(entry["before"].keys())


def test_duplicate_upload_returns_409(client):
    file_bytes = _csv_bytes([_row(9001)])
    first = _upload(client, file_bytes)
    assert first.status_code == 200

    second = _upload(client, file_bytes)
    assert second.status_code == 409
    data = second.get_json()
    assert data["status"] == "duplicate"


def test_missing_columns_returns_400(client):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["shift_id", "employee_id"])
    writer.writeheader()
    writer.writerow({"shift_id": 1, "employee_id": EMPLOYEE_ID})

    res = _upload(client, buf.getvalue().encode("utf-8"))
    assert res.status_code == 400
    assert res.get_json()["status"] == "rejected"


def test_twin_reflects_import_through_read_api(client, digital_twin_repo):
    _upload(client, _csv_bytes([_row(9001, total_sales_ils=1800, gross_profit_ils=1260, hours_worked=9)]))

    res = client.get(f"/employees/{EMPLOYEE_ID}/twin")
    assert res.status_code == 200
    twin = res.get_json()["digital_twin"]
    assert twin["completed_shifts_total"] == 1
    assert twin["twin_version"] == 2
    assert twin["profile_confidence"] > 0.35


def test_existing_employee_apis_unaffected(client):
    res = client.get("/employees")
    assert res.status_code == 200
    assert any(e["employee_id"] == EMPLOYEE_ID for e in res.get_json()["employees"])
