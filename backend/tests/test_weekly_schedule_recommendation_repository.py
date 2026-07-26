import pytest

from repositories.exceptions import ItemNotFoundError


def test_create_defaults_status_candidate(weekly_schedule_recommendation_repo):
    schedule = weekly_schedule_recommendation_repo.create({
        "schedule_id": "sched-0001", "scheduling_cycle_id": "cycle-0001", "label": "Best Overall Balance",
    })
    assert schedule["status"] == "candidate"
    assert "created_at" in schedule


def test_list_for_cycle_filters_by_cycle(weekly_schedule_recommendation_repo):
    weekly_schedule_recommendation_repo.create({"schedule_id": "s1", "scheduling_cycle_id": "cycle-a"})
    weekly_schedule_recommendation_repo.create({"schedule_id": "s2", "scheduling_cycle_id": "cycle-a"})
    weekly_schedule_recommendation_repo.create({"schedule_id": "s3", "scheduling_cycle_id": "cycle-b"})

    cycle_a_schedules = weekly_schedule_recommendation_repo.list_for_cycle("cycle-a")
    assert {s["schedule_id"] for s in cycle_a_schedules} == {"s1", "s2"}


def test_select_marks_selected(weekly_schedule_recommendation_repo):
    weekly_schedule_recommendation_repo.create({"schedule_id": "s1", "scheduling_cycle_id": "cycle-a"})
    selected = weekly_schedule_recommendation_repo.select("s1", selected_by="Manager A")
    assert selected["status"] == "selected"
    assert selected["selected_by"] == "Manager A"
    assert "selected_at" in selected


def test_select_demotes_previous_selection_in_same_cycle(weekly_schedule_recommendation_repo):
    weekly_schedule_recommendation_repo.create({"schedule_id": "s1", "scheduling_cycle_id": "cycle-a"})
    weekly_schedule_recommendation_repo.create({"schedule_id": "s2", "scheduling_cycle_id": "cycle-a"})

    weekly_schedule_recommendation_repo.select("s1")
    weekly_schedule_recommendation_repo.select("s2")

    assert weekly_schedule_recommendation_repo.get("s1")["status"] == "candidate"
    assert weekly_schedule_recommendation_repo.get("s2")["status"] == "selected"


def test_select_does_not_affect_other_cycles(weekly_schedule_recommendation_repo):
    weekly_schedule_recommendation_repo.create({"schedule_id": "s1", "scheduling_cycle_id": "cycle-a"})
    weekly_schedule_recommendation_repo.create({"schedule_id": "s2", "scheduling_cycle_id": "cycle-b"})

    weekly_schedule_recommendation_repo.select("s1")
    weekly_schedule_recommendation_repo.select("s2")

    assert weekly_schedule_recommendation_repo.get("s1")["status"] == "selected"
    assert weekly_schedule_recommendation_repo.get("s2")["status"] == "selected"


def test_select_unknown_schedule_raises(weekly_schedule_recommendation_repo):
    with pytest.raises(ItemNotFoundError):
        weekly_schedule_recommendation_repo.select("does-not-exist")


def test_list_all_sorted_newest_first(weekly_schedule_recommendation_repo):
    weekly_schedule_recommendation_repo.create({
        "schedule_id": "older", "scheduling_cycle_id": "cycle-a", "created_at": "2026-01-01T00:00:00+00:00",
    })
    weekly_schedule_recommendation_repo.create({
        "schedule_id": "newer", "scheduling_cycle_id": "cycle-a", "created_at": "2026-06-01T00:00:00+00:00",
    })
    schedules = weekly_schedule_recommendation_repo.list_all()
    assert [s["schedule_id"] for s in schedules] == ["newer", "older"]
