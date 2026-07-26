"""API tests for the shift-submission routes, against isolated Test*-
prefixed tables (see tests/conftest.py).
"""
import csv
import io
from datetime import date, timedelta

import pytest

import app as app_module
from services import shift_submission_service as shift_submissions

FUTURE_DATE = (date.today() + timedelta(days=7)).isoformat()


def _csv_bytes(rows):
    columns = ["employee_id", "date", "shift_type", "available"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8")


def _row(employee_id, date_str=FUTURE_DATE, shift_type="Evening", available="true"):
    return {"employee_id": employee_id, "date": date_str, "shift_type": shift_type, "available": available}


@pytest.fixture
def client(employee_repo, weekly_shift_submission_repo, shift_submission_batch_repo, monkeypatch):
    monkeypatch.setattr(shift_submissions, "EmployeeRepository", lambda: employee_repo)
    monkeypatch.setattr(shift_submissions, "WeeklyShiftSubmissionRepository", lambda: weekly_shift_submission_repo)
    monkeypatch.setattr(shift_submissions, "ShiftSubmissionBatchRepository", lambda: shift_submission_batch_repo)
    monkeypatch.setattr(app_module, "EmployeeRepository", lambda: employee_repo)

    employee_repo.create({
        "employee_id": 9501, "full_name": "API Sub Employee", "gender": "Female", "age": 28,
        "role": "employee", "branch_id": 1, "branch_city": "Tel Aviv",
        "tenure_months": 12, "status": "active",
    })

    app_module.app.testing = True
    return app_module.app.test_client()


def _upload(client, file_bytes, filename="weekly.csv"):
    return client.post(
        "/shift-submissions/upload",
        data={"file": (io.BytesIO(file_bytes), filename)},
        content_type="multipart/form-data",
    )


def test_no_file_returns_400(client):
    res = client.post("/shift-submissions/upload", data={}, content_type="multipart/form-data")
    assert res.status_code == 400


def test_valid_upload_returns_batch(client):
    res = _upload(client, _csv_bytes([_row(9501)]))
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "pending_review"
    assert data["rows_valid"] == 1
    assert "batch_id" in data


def test_duplicate_upload_returns_409(client):
    file_bytes = _csv_bytes([_row(9501)])
    first = _upload(client, file_bytes)
    assert first.status_code == 200

    second = _upload(client, file_bytes)
    assert second.status_code == 409
    assert second.get_json()["status"] == "duplicate"


def test_missing_columns_returns_400(client):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["employee_id"])
    writer.writeheader()
    writer.writerow({"employee_id": 9501})
    res = _upload(client, buf.getvalue().encode("utf-8"))
    assert res.status_code == 400
    assert res.get_json()["status"] == "rejected"


def test_get_batch(client):
    upload_res = _upload(client, _csv_bytes([_row(9501)]))
    batch_id = upload_res.get_json()["batch_id"]

    res = client.get(f"/shift-submissions/{batch_id}")
    assert res.status_code == 200
    assert res.get_json()["batch_id"] == batch_id


def test_get_unknown_batch_returns_404(client):
    res = client.get("/shift-submissions/does-not-exist")
    assert res.status_code == 404


def test_confirm_batch(client):
    upload_res = _upload(client, _csv_bytes([_row(9501)]))
    batch_id = upload_res.get_json()["batch_id"]

    confirm_res = client.post(f"/shift-submissions/{batch_id}/confirm")
    assert confirm_res.status_code == 200
    assert confirm_res.get_json()["status"] == "confirmed"


def test_confirm_twice_returns_409(client):
    upload_res = _upload(client, _csv_bytes([_row(9501)]))
    batch_id = upload_res.get_json()["batch_id"]
    client.post(f"/shift-submissions/{batch_id}/confirm")

    second = client.post(f"/shift-submissions/{batch_id}/confirm")
    assert second.status_code == 409


def test_confirm_unknown_batch_returns_404(client):
    res = client.post("/shift-submissions/does-not-exist/confirm")
    assert res.status_code == 404


def test_list_batches(client):
    _upload(client, _csv_bytes([_row(9501)]))
    res = client.get("/shift-submissions")
    assert res.status_code == 200
    assert len(res.get_json()["batches"]) == 1
