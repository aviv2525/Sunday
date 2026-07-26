"""API tests for the DynamoDB-backed employee read endpoints.

Uses the same TestEmployees/TestDigitalTwins tables (and auto-clearing
fixtures) as the repository tests -- see tests/conftest.py. app.py's
EmployeeRepository/DigitalTwinRepository references are monkeypatched for
the duration of each test to resolve to those isolated test tables, so
these tests never touch the real Employees/DigitalTwins tables.
"""
import pytest

import app as app_module


def _make_employee(employee_id, **overrides):
    employee = {
        "employee_id": employee_id,
        "full_name": f"Test Employee {employee_id}",
        "gender": "Male",
        "age": 30,
        "role": "employee",
        "branch_id": 1,
        "branch_city": "Tel Aviv",
        "tenure_months": 12,
        "calculated_performance_score": 75.5,
        "status": "active",
    }
    employee.update(overrides)
    return employee


TEST_TWIN_FIELDS = {
    "overall_twin_score": 84.4,
    "profile_confidence": 0.95,
    "preferred_shift": "Evening",
    "sales_readiness_score": 83.9,
    "customer_service_score": 85.1,
    "reliability_score": 82.8,
    "teamwork_score": 79.5,
    "initiative_score": 96.8,
    "availability_score": 90.0,
    "retention_intent_score": 68.0,
    "physical_readiness_score": 86.2,
    "completed_shifts_total": 101,
}


@pytest.fixture
def api_client(employee_repo, digital_twin_repo, monkeypatch):
    monkeypatch.setattr(app_module, "EmployeeRepository", lambda: employee_repo)
    monkeypatch.setattr(app_module, "DigitalTwinRepository", lambda: digital_twin_repo)
    app_module.app.testing = True
    return app_module.app.test_client()


@pytest.fixture
def two_employees(employee_repo, digital_twin_repo, api_client):
    """employee 5000 has a twin; employee 5001 intentionally does not."""
    employee_repo.create(_make_employee(5000))
    employee_repo.create(_make_employee(5001))
    digital_twin_repo.create({"employee_id": 5000, **TEST_TWIN_FIELDS})
    return api_client


@pytest.fixture
def eighty_two_employees(employee_repo, digital_twin_repo, api_client):
    for i in range(82):
        employee_repo.create(_make_employee(6000 + i))
    digital_twin_repo.create({"employee_id": 6000, **TEST_TWIN_FIELDS})
    return api_client


def test_get_employees_returns_all_82(eighty_two_employees):
    res = eighty_two_employees.get("/employees")
    assert res.status_code == 200
    assert len(res.get_json()["employees"]) == 82


def test_get_employees_includes_twin_summary_fields(two_employees):
    res = two_employees.get("/employees")
    data = res.get_json()
    emp = next(e for e in data["employees"] if e["employee_id"] == 5000)

    assert emp["overall_twin_score"] == 84.4
    assert emp["profile_confidence"] == 0.95
    assert emp["preferred_shift"] == "Evening"
    assert emp["sales_readiness_score"] == 83.9
    assert emp["customer_service_score"] == 85.1
    assert emp["reliability_score"] == 82.8
    assert emp["teamwork_score"] == 79.5
    assert emp["initiative_score"] == 96.8

    # backward-compat: original field kept, alias added
    assert emp["calculated_performance_score"] == 75.5
    assert emp["performance_score"] == 75.5


def test_get_employees_without_twin_has_no_twin_fields_injected(two_employees):
    res = two_employees.get("/employees")
    data = res.get_json()
    emp = next(e for e in data["employees"] if e["employee_id"] == 5001)
    assert "overall_twin_score" not in emp


def test_get_employee_detail_returns_employee_and_twin_summary(two_employees):
    res = two_employees.get("/employees/5000")
    assert res.status_code == 200
    data = res.get_json()
    assert data["employee"]["employee_id"] == 5000
    assert data["employee"]["performance_score"] == 75.5
    assert data["digital_twin_summary"]["overall_twin_score"] == 84.4
    assert data["digital_twin_summary"]["profile_confidence"] == 0.95


def test_get_employee_detail_without_twin_returns_null_summary(two_employees):
    res = two_employees.get("/employees/5001")
    assert res.status_code == 200
    data = res.get_json()
    assert data["employee"]["employee_id"] == 5001
    assert data["digital_twin_summary"] is None


def test_get_employee_twin_returns_full_twin(two_employees):
    res = two_employees.get("/employees/5000/twin")
    assert res.status_code == 200
    twin = res.get_json()["digital_twin"]
    assert twin["employee_id"] == 5000
    assert twin["completed_shifts_total"] == 101
    assert twin["overall_twin_score"] == 84.4


def test_invalid_employee_id_returns_400(two_employees):
    assert two_employees.get("/employees/not-a-number").status_code == 400
    assert two_employees.get("/employees/not-a-number/twin").status_code == 400


def test_unknown_employee_returns_404(two_employees):
    res = two_employees.get("/employees/999999")
    assert res.status_code == 404


def test_unknown_twin_returns_404_for_existing_employee(two_employees):
    res = two_employees.get("/employees/5001/twin")
    assert res.status_code == 404


def test_unknown_twin_route_returns_404_for_unknown_employee(two_employees):
    res = two_employees.get("/employees/999999/twin")
    assert res.status_code == 404


def test_decimal_values_are_json_serializable(two_employees):
    res = two_employees.get("/employees/5000/twin")
    assert res.status_code == 200
    twin = res.get_json()["digital_twin"]
    assert isinstance(twin["overall_twin_score"], float)
    assert isinstance(twin["completed_shifts_total"], int)


def test_get_employees_does_not_touch_s3(two_employees, monkeypatch):
    def _boom(*args, **kwargs):
        raise AssertionError("GET /employees must not call S3 -- it should read from DynamoDB only")

    monkeypatch.setattr(app_module.s3_client, "get_object", _boom)
    res = two_employees.get("/employees")
    assert res.status_code == 200
