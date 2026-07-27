"""The single entry point Flask calls (mirrors ai_assistant_service.py's
role for the legacy assistant). Ties together AgentSessions persistence,
the LangGraph MVP graph, and the model provider -- never lets an agent
request crash the application.
"""
import uuid

from agent import config
from agent.graph import run_turn
from agent.observability import tracing
from agent.providers.ollama_provider import OllamaProvider
from agent.state import new_state
from repositories.agent_session_repository import AgentSessionRepository


def ask(question, session_id=None, user_id=None, branch_id=None, selected_week=None, session_repo=None, provider=None):
    session_repo = session_repo or AgentSessionRepository()
    user_id = user_id or config.DEFAULT_OPERATOR_USER_ID
    session_id = session_id or str(uuid.uuid4())

    session = session_repo.get_or_create(session_id, user_id=user_id, branch_id=branch_id, selected_week=selected_week)

    state = new_state(
        session_id=session_id,
        user_id=user_id,
        question=question,
        branch_id=branch_id if branch_id is not None else session.get("branch_id"),
        selected_week=selected_week if selected_week is not None else session.get("selected_week"),
        conversation_summary=session.get("conversation_summary", ""),
        planning_context=session.get("planning_context", {}),
    )

    # One trace per turn (see agent/observability/tracing.py) -- every node's
    # own start_observation() call (guardrails, classify-intent, tool calls,
    # the generation) nests under this root instead of becoming its own
    # disconnected trace, and evaluation.py's score_trace() lands on this
    # same trace since it runs while this root observation is still active.
    with tracing.start_trace(
        "handle-agent-turn", user_id=user_id, session_id=session_id, input=question, tags=["ai-agent"],
    ) as trace_span:
        state["trace_id"] = tracing.get_trace_id()
        response, final_state = run_turn(state, provider=provider)
        trace_span.update(
            output=response.get("answer"),
            metadata={
                "intent": final_state.get("intent"),
                "model": final_state.get("model"),
                "mode": final_state.get("mode"),
                "prompt_version": final_state.get("prompt_version"),
                "confidence": final_state.get("confidence"),
                "branch_id": final_state.get("branch_id"),
                "selected_week": final_state.get("selected_week"),
                "blocked": final_state.get("blocked", False),
            },
        )

    _persist_session_updates(session_repo, session_id, session, branch_id, selected_week, final_state)

    response["session_id"] = session_id
    return response


def _extract_planning_context_updates(tool_call_log):
    """Pulls only small identifiers out of this turn's tool results -- never
    the raw result payload itself (Digital Twin scores, schedule shift
    detail, etc. are re-fetched fresh next time, not cached here).
    """
    updates = {}
    for call in tool_call_log:
        if call.get("error"):
            continue
        result = call.get("result")
        if not isinstance(result, dict):
            continue

        if call["tool_name"] == "GenerateSchedule":
            schedules = result.get("schedules") or []
            if schedules:
                updates["last_schedule_id"] = schedules[0]["schedule_id"]
            cycle = result.get("scheduling_cycle") or {}
            if cycle.get("scheduling_cycle_id"):
                updates["last_scheduling_cycle_id"] = cycle["scheduling_cycle_id"]
        elif call["tool_name"] == "ExplainSchedule" and result.get("schedule"):
            updates["last_schedule_id"] = result["schedule"]["schedule_id"]
        elif call["tool_name"] == "GetCycleWithSchedules":
            cycle = result.get("scheduling_cycle") or {}
            if cycle.get("scheduling_cycle_id"):
                updates["last_scheduling_cycle_id"] = cycle["scheduling_cycle_id"]

    return updates


def _persist_session_updates(session_repo, session_id, session, branch_id, selected_week, final_state):
    """Only compact identifiers/summaries are written back -- never a raw
    Digital Twin/Chemistry/schedule payload (see agent/config.py and
    docs/ai_agent_implementation_plan.md Phase 1).
    """
    updates = {}
    if branch_id is not None:
        updates["branch_id"] = branch_id
    if selected_week is not None:
        updates["selected_week"] = selected_week

    planning_context = dict(session.get("planning_context") or {})
    planning_context.update(_extract_planning_context_updates(final_state.get("tool_call_log", [])))
    updates["planning_context"] = planning_context

    updates["recent_tool_context"] = [
        {"tool_name": call["tool_name"], "ok": call.get("error") is None}
        for call in final_state.get("tool_call_log", [])
    ][-config.AGENT_SESSION_MAX_TOOL_CONTEXT:]

    session_repo.update(session_id, updates)


def status(provider=None):
    provider = provider or OllamaProvider()
    return provider.status()
