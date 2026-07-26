import pytest

from repositories.employee_chemistry_repository import context_key, pair_key
from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError


def test_pair_key_is_order_independent():
    assert pair_key(101, 104) == pair_key(104, 101)


def test_context_key_format():
    assert context_key("Tel Aviv", "Monday") == "Tel Aviv#Monday"


def _record(employee_a=101, employee_b=104, branch_city="Tel Aviv", weekday="Monday", **overrides):
    base = {
        "pair_key": pair_key(employee_a, employee_b),
        "context_key": context_key(branch_city, weekday),
        "employee_a": min(employee_a, employee_b),
        "employee_b": max(employee_a, employee_b),
        "branch_city": branch_city,
        "weekday": weekday,
        "shifts_together": 1,
        "total_sales_ils": 1000.0,
        "total_profit_ils": 600.0,
        "cash_issues": 0,
        "chemistry_score": 10.0,
    }
    base.update(overrides)
    return base


def test_create_and_get(chemistry_repo):
    record = _record()
    chemistry_repo.create(record)

    result = chemistry_repo.get(record["pair_key"], record["context_key"])

    assert result["employee_a"] == 101
    assert result["employee_b"] == 104
    assert result["chemistry_score"] == 10.0


def test_get_missing_returns_none(chemistry_repo):
    assert chemistry_repo.get(pair_key(1, 2), context_key("Nowhere", "Monday")) is None


def test_create_rejects_duplicate(chemistry_repo):
    record = _record()
    chemistry_repo.create(record)

    with pytest.raises(ItemAlreadyExistsError):
        chemistry_repo.create(record)


def test_update_existing_record(chemistry_repo):
    record = _record()
    chemistry_repo.create(record)

    updated = chemistry_repo.update(
        record["pair_key"], record["context_key"],
        {"shifts_together": 2, "chemistry_score": 15.0},
    )

    assert updated["shifts_together"] == 2
    assert updated["chemistry_score"] == 15.0


def test_update_missing_record_raises(chemistry_repo):
    with pytest.raises(ItemNotFoundError):
        chemistry_repo.update(pair_key(1, 2), context_key("Nowhere", "Monday"), {"chemistry_score": 1.0})


def test_list_all_returns_every_pair(chemistry_repo):
    chemistry_repo.create(_record(employee_a=101, employee_b=104))
    chemistry_repo.create(_record(employee_a=101, employee_b=106, weekday="Tuesday"))

    all_records = chemistry_repo.list_all()

    assert len(all_records) == 2
