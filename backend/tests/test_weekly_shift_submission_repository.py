import pytest

from repositories.exceptions import ItemAlreadyExistsError


def test_create_and_exists(weekly_shift_submission_repo):
    weekly_shift_submission_repo.create({
        "employee_id": 9001, "date": "2026-07-27", "shift_type": "Evening",
        "available": True, "batch_id": "batch-1",
    })
    assert weekly_shift_submission_repo.exists(9001, "batch-1", "2026-07-27", "Evening")
    assert not weekly_shift_submission_repo.exists(9001, "batch-1", "2026-07-27", "Morning")
    assert not weekly_shift_submission_repo.exists(9001, "batch-2", "2026-07-27", "Evening")


def test_create_rejects_duplicate_within_same_batch(weekly_shift_submission_repo):
    weekly_shift_submission_repo.create({
        "employee_id": 9001, "date": "2026-07-27", "shift_type": "Evening",
        "available": True, "batch_id": "batch-1",
    })
    with pytest.raises(ItemAlreadyExistsError):
        weekly_shift_submission_repo.create({
            "employee_id": 9001, "date": "2026-07-27", "shift_type": "Evening",
            "available": False, "batch_id": "batch-1",
        })


def test_create_allows_same_slot_in_a_different_batch(weekly_shift_submission_repo):
    # This is the bug fix: an older batch (e.g. a stale test upload) must
    # never block a newer batch from storing its own answer for the exact
    # same employee/date/shift -- each batch owns its own submission rows.
    weekly_shift_submission_repo.create({
        "employee_id": 9001, "date": "2026-07-27", "shift_type": "Evening",
        "available": True, "batch_id": "batch-1",
    })
    # Does not raise, even though batch-1 already has this exact slot.
    weekly_shift_submission_repo.create({
        "employee_id": 9001, "date": "2026-07-27", "shift_type": "Evening",
        "available": False, "batch_id": "batch-2",
    })

    results = weekly_shift_submission_repo.get_for_employee(9001)
    assert len(results) == 2
    assert {r["batch_id"] for r in results} == {"batch-1", "batch-2"}


def test_get_for_employee(weekly_shift_submission_repo):
    weekly_shift_submission_repo.create({
        "employee_id": 9001, "date": "2026-07-27", "shift_type": "Evening",
        "available": True, "batch_id": "batch-1",
    })
    weekly_shift_submission_repo.create({
        "employee_id": 9001, "date": "2026-07-28", "shift_type": "Morning",
        "available": True, "batch_id": "batch-1",
    })
    weekly_shift_submission_repo.create({
        "employee_id": 9002, "date": "2026-07-27", "shift_type": "Evening",
        "available": True, "batch_id": "batch-1",
    })

    results = weekly_shift_submission_repo.get_for_employee(9001)
    assert len(results) == 2
    assert all(r["employee_id"] == 9001 for r in results)


def test_list_all(weekly_shift_submission_repo):
    weekly_shift_submission_repo.create({
        "employee_id": 9001, "date": "2026-07-27", "shift_type": "Evening",
        "available": True, "batch_id": "batch-1",
    })
    weekly_shift_submission_repo.create({
        "employee_id": 9002, "date": "2026-07-27", "shift_type": "Morning",
        "available": False, "batch_id": "batch-1",
    })

    results = weekly_shift_submission_repo.list_all()
    assert len(results) == 2
