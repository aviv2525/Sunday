"""Shared LangGraph state -- a reduced slice of the full technical design's
Section 2.3 schema, scoped to exactly what the MVP's 7 use cases need (see
docs/ai_agent_implementation_plan.md Section 5). Never grows to hold raw
Digital Twin/Chemistry/schedule payloads long-term -- those live in
tool_results for the current turn only; AgentSessions (Phase 1) persists
only identifiers and short summaries across turns.
"""
from typing import Any, Optional, TypedDict


class ToolCall(TypedDict):
    tool_name: str
    args: dict
    result: Any
    error: Optional[str]


class AgentState(TypedDict, total=False):
    # Conversation state
    session_id: str
    user_id: str
    trace_id: Optional[str]
    question: str
    conversation_summary: str

    # Branch / week context (carried across turns via AgentSessions)
    branch_id: Optional[int]
    selected_week: Optional[str]

    # Planning context (carried across turns via AgentSessions)
    planning_context: dict

    # This-turn working state
    intent: Optional[str]
    planned_tool_calls: list  # [{"tool_name": str, "args": dict}, ...]
    tool_call_log: list  # [ToolCall, ...] -- actually executed, with results
    guardrail_events: list  # [{"layer": str, "check": str, "decision": "allow"|"reject", "reason": str}, ...]

    # Output
    answer: Optional[str]
    confidence: Optional[str]  # "high" | "medium" | "low"
    blocked: bool
    block_reason: Optional[str]
    model: Optional[str]
    mode: Optional[str]
    prompt_version: Optional[str]


def new_state(session_id, user_id, question, branch_id=None, selected_week=None,
              conversation_summary="", planning_context=None, trace_id=None):
    return AgentState(
        session_id=session_id,
        user_id=user_id,
        trace_id=trace_id,
        question=question,
        conversation_summary=conversation_summary,
        branch_id=branch_id,
        selected_week=selected_week,
        planning_context=planning_context or {},
        intent=None,
        planned_tool_calls=[],
        tool_call_log=[],
        guardrail_events=[],
        answer=None,
        confidence=None,
        blocked=False,
        block_reason=None,
    )
