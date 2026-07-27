from agent.observability import tracing

# Tools whose result is rendered as a rich UI card in the frontend (not
# just described in prose). Deliberately a small, explicit allowlist --
# every field here is already fully exposed by an existing REST endpoint
# (GET /employees, GET /employees/<id>, GET /weekly-schedules/<id>), so
# surfacing it in the chat response is not a new data exposure, just a
# richer rendering of data the app already shows elsewhere. Ranking
# results (up to dozens of employees) and single-schedule explanations
# are deliberately excluded -- the LLM's own Markdown table already
# covers those better than a large card grid would.
_CARD_RENDERABLE_TOOLS = {"GetEmployee", "CompareEmployees", "GenerateSchedule", "CompareAlternatives"}


def run(state):
    return {
        "answer": state.get("answer"),
        "confidence": state.get("confidence"),
        "blocked": state.get("blocked", False),
        "intent": state.get("intent"),
        "tool_calls_made": [
            {
                "tool_name": call["tool_name"],
                "ok": call.get("error") is None,
                "activity_label": call.get("activity_label"),
                "result": call.get("result") if call["tool_name"] in _CARD_RENDERABLE_TOOLS and call.get("error") is None else None,
            }
            for call in state.get("tool_call_log", [])
        ],
        "model": state.get("model"),
        "mode": state.get("mode"),
        "trace_id": state.get("trace_id"),
        # None whenever Langfuse isn't configured (get_trace_url no-ops) --
        # frontend only renders the "View trace" link when this is set.
        "trace_url": tracing.get_trace_url(state.get("trace_id")) if state.get("trace_id") else None,
        "session_id": state.get("session_id"),
    }
