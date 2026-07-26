import pytest

from repositories.exceptions import ItemNotFoundError


def test_create_defaults_status_completed(shift_simulation_repo):
    sim = shift_simulation_repo.create({"simulation_id": "sim-0001", "source": "csv_upload"})
    assert sim["status"] == "completed"
    assert "created_at" in sim


def test_create_respects_explicit_status(shift_simulation_repo):
    sim = shift_simulation_repo.create({"simulation_id": "sim-0001", "status": "pending_confirmation"})
    assert sim["status"] == "pending_confirmation"


def test_get_returns_none_when_missing(shift_simulation_repo):
    assert shift_simulation_repo.get("does-not-exist") is None


def test_update_changes_status(shift_simulation_repo):
    shift_simulation_repo.create({"simulation_id": "sim-0001", "status": "pending_confirmation"})
    updated = shift_simulation_repo.update("sim-0001", {"status": "completed"})
    assert updated["status"] == "completed"
    assert shift_simulation_repo.get("sim-0001")["status"] == "completed"


def test_update_unknown_simulation_raises(shift_simulation_repo):
    with pytest.raises(ItemNotFoundError):
        shift_simulation_repo.update("does-not-exist", {"status": "completed"})


def test_list_all_sorted_newest_first(shift_simulation_repo):
    shift_simulation_repo.create({"simulation_id": "older", "created_at": "2026-01-01T00:00:00+00:00"})
    shift_simulation_repo.create({"simulation_id": "newer", "created_at": "2026-06-01T00:00:00+00:00"})
    sims = shift_simulation_repo.list_all()
    assert [s["simulation_id"] for s in sims] == ["newer", "older"]
