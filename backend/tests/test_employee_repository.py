import pytest

from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError


def _employee(employee_id, **overrides):
    base = {
        "employee_id": employee_id,
        "full_name": "Test Employee",
        "status": "active",
        "role": "employee",
        "branch_id": 1,
    }
    base.update(overrides)
    return base


def test_create_and_get(employee_repo):
    employee_repo.create(_employee(9001))

    result = employee_repo.get(9001)

    assert result["employee_id"] == 9001
    assert result["full_name"] == "Test Employee"
    assert "created_at" in result
    assert "updated_at" in result


def test_get_missing_returns_none(employee_repo):
    assert employee_repo.get(123456) is None


def test_create_rejects_duplicate(employee_repo):
    employee_repo.create(_employee(9002))

    with pytest.raises(ItemAlreadyExistsError):
        employee_repo.create(_employee(9002))


def test_list_all_include_and_exclude_inactive(employee_repo):
    employee_repo.create(_employee(9003))
    employee_repo.create(_employee(9004, status="inactive"))

    all_employees = employee_repo.list_all()
    active_only = employee_repo.list_all(include_inactive=False)

    all_ids = {e["employee_id"] for e in all_employees}
    active_ids = {e["employee_id"] for e in active_only}

    assert {9003, 9004}.issubset(all_ids)
    assert 9003 in active_ids
    assert 9004 not in active_ids


def test_update(employee_repo):
    employee_repo.create(_employee(9005))

    updated = employee_repo.update(9005, {"role": "shift_manager"})

    assert updated["role"] == "shift_manager"
    assert employee_repo.get(9005)["role"] == "shift_manager"


def test_update_missing_employee_raises(employee_repo):
    with pytest.raises(ItemNotFoundError):
        employee_repo.update(999999, {"role": "X"})


def test_soft_delete_sets_status_and_keeps_item(employee_repo):
    employee_repo.create(_employee(9006))

    employee_repo.soft_delete(9006)

    result = employee_repo.get(9006)
    assert result is not None
    assert result["status"] == "inactive"
    assert "updated_at" in result


def test_update_onboarding_status(employee_repo):
    employee_repo.create(_employee(9007, onboarding_status="pending_questionnaire"))

    employee_repo.update_onboarding_status(9007, "twin_generated")

    assert employee_repo.get(9007)["onboarding_status"] == "twin_generated"


def test_exists(employee_repo):
    assert employee_repo.exists(9008) is False
    employee_repo.create(_employee(9008))
    assert employee_repo.exists(9008) is True
