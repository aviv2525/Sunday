import pytest

from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError


def test_create_defaults_to_pending_review(shift_submission_batch_repo):
    batch = shift_submission_batch_repo.create({"batch_id": "b1", "week": "2026-07-27", "row_count": 5})
    assert batch["status"] == "pending_review"
    assert "uploaded_at" in batch


def test_create_rejects_duplicate(shift_submission_batch_repo):
    shift_submission_batch_repo.create({"batch_id": "b1", "row_count": 5})
    with pytest.raises(ItemAlreadyExistsError):
        shift_submission_batch_repo.create({"batch_id": "b1", "row_count": 9})


def test_confirm_flips_status(shift_submission_batch_repo):
    shift_submission_batch_repo.create({"batch_id": "b1", "row_count": 5})
    confirmed = shift_submission_batch_repo.confirm("b1")
    assert confirmed["status"] == "confirmed"
    assert "confirmed_at" in confirmed

    stored = shift_submission_batch_repo.get("b1")
    assert stored["status"] == "confirmed"


def test_confirm_unknown_batch_raises_not_found(shift_submission_batch_repo):
    with pytest.raises(ItemNotFoundError):
        shift_submission_batch_repo.confirm("does-not-exist")


def test_confirm_already_confirmed_raises(shift_submission_batch_repo):
    shift_submission_batch_repo.create({"batch_id": "b1", "row_count": 5})
    shift_submission_batch_repo.confirm("b1")
    with pytest.raises(ItemAlreadyExistsError):
        shift_submission_batch_repo.confirm("b1")


def test_list_all_sorted_newest_first(shift_submission_batch_repo):
    shift_submission_batch_repo.create({"batch_id": "older", "uploaded_at": "2026-01-01T00:00:00+00:00"})
    shift_submission_batch_repo.create({"batch_id": "newer", "uploaded_at": "2026-06-01T00:00:00+00:00"})

    batches = shift_submission_batch_repo.list_all()
    assert [b["batch_id"] for b in batches] == ["newer", "older"]
