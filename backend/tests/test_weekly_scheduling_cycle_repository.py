import pytest

from repositories.exceptions import ItemNotFoundError


def test_create_defaults_status_and_created_at(weekly_scheduling_cycle_repo):
    cycle = weekly_scheduling_cycle_repo.create({
        "scheduling_cycle_id": "cycle-0001", "submission_batch_id": "b1", "branch_id": 1,
    })
    assert cycle["status"] == "generated"
    assert "created_at" in cycle


def test_get_returns_none_when_missing(weekly_scheduling_cycle_repo):
    assert weekly_scheduling_cycle_repo.get("does-not-exist") is None


def test_update_changes_status(weekly_scheduling_cycle_repo):
    weekly_scheduling_cycle_repo.create({"scheduling_cycle_id": "cycle-0001", "submission_batch_id": "b1", "branch_id": 1})
    updated = weekly_scheduling_cycle_repo.update("cycle-0001", {"status": "schedule_selected"})
    assert updated["status"] == "schedule_selected"
    assert weekly_scheduling_cycle_repo.get("cycle-0001")["status"] == "schedule_selected"


def test_update_unknown_cycle_raises(weekly_scheduling_cycle_repo):
    with pytest.raises(ItemNotFoundError):
        weekly_scheduling_cycle_repo.update("does-not-exist", {"status": "schedule_selected"})


def test_list_all_sorted_newest_first(weekly_scheduling_cycle_repo):
    weekly_scheduling_cycle_repo.create({
        "scheduling_cycle_id": "older", "submission_batch_id": "b1", "branch_id": 1,
        "created_at": "2026-01-01T00:00:00+00:00",
    })
    weekly_scheduling_cycle_repo.create({
        "scheduling_cycle_id": "newer", "submission_batch_id": "b2", "branch_id": 1,
        "created_at": "2026-06-01T00:00:00+00:00",
    })
    cycles = weekly_scheduling_cycle_repo.list_all()
    assert [c["scheduling_cycle_id"] for c in cycles] == ["newer", "older"]
