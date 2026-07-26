import time

import pytest

from repositories.exceptions import ItemNotFoundError


def test_get_missing_session_returns_none(agent_session_repo):
    assert agent_session_repo.get("sess-missing") is None


def test_create_sets_compact_fields_and_ttl(agent_session_repo):
    session = agent_session_repo.create("sess-1", user_id="operator-mvp", branch_id=1, selected_week="2026-07-27")

    assert session["session_id"] == "sess-1"
    assert session["user_id"] == "operator-mvp"
    assert session["branch_id"] == 1
    assert session["selected_week"] == "2026-07-27"
    assert session["conversation_summary"] == ""
    assert session["planning_context"] == {}
    assert session["recent_tool_context"] == []
    assert session["expires_at"] > time.time()


def test_get_or_create_returns_existing_without_overwriting(agent_session_repo):
    first = agent_session_repo.create("sess-2", user_id="operator-mvp")
    agent_session_repo.update("sess-2", {"conversation_summary": "asked about employee 101"})

    fetched = agent_session_repo.get_or_create("sess-2", user_id="operator-mvp")

    assert fetched["conversation_summary"] == "asked about employee 101"
    assert fetched["created_at"] == first["created_at"]


def test_update_merges_fields_and_slides_expiry(agent_session_repo):
    created = agent_session_repo.create("sess-3", user_id="operator-mvp")

    updated = agent_session_repo.update("sess-3", {
        "planning_context": {"last_schedule_id": "sched-0001"},
        "recent_tool_context": [{"tool_name": "GetEmployee", "timestamp": "t1", "result_summary": "employee 101"}],
    })

    assert updated["planning_context"] == {"last_schedule_id": "sched-0001"}
    assert updated["recent_tool_context"][0]["tool_name"] == "GetEmployee"
    assert updated["user_id"] == "operator-mvp"  # untouched fields survive
    assert updated["expires_at"] >= created["expires_at"]


def test_update_missing_session_raises(agent_session_repo):
    with pytest.raises(ItemNotFoundError):
        agent_session_repo.update("sess-missing", {"conversation_summary": "x"})


def test_delete_removes_session(agent_session_repo):
    agent_session_repo.create("sess-4", user_id="operator-mvp")
    agent_session_repo.delete("sess-4")
    assert agent_session_repo.get("sess-4") is None
