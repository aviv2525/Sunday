"""Trace and Evaluation node: an inline, cheap, rule-based online check
(groundedness, business-rule, confidence) -- NOT the full offline
evaluation suite (agent/evaluation/offline_runner.py), which runs
separately, out of band. This node's job is to gate/flag a single
response before it reaches the user, and to log a score to the trace
either way.
"""
from agent.guardrails import output_guardrails
from agent.observability import tracing


def run(state):
    if state.get("blocked"):
        return state

    with tracing.start_observation(
        "check-output-guardrail", as_type="guardrail", input={"answer": state.get("answer", "")},
    ) as span:
        groundedness = output_guardrails.check_groundedness(state.get("answer", ""), state["tool_call_log"])
        state["guardrail_events"].append({
            "layer": "output", "check": "groundedness", "decision": "allow" if groundedness["grounded"] else "flag",
            "reason": groundedness["reason"],
        })

        threshold_violations = output_guardrails.check_business_rules(state["tool_call_log"])
        if threshold_violations:
            state["guardrail_events"].append({
                "layer": "output", "check": "business_rule_minimum_thresholds", "decision": "flag",
                "reason": f"{len(threshold_violations)} schedule(s) fail minimum thresholds",
            })

        confidence = output_guardrails.confidence_from_tool_results(state["tool_call_log"])
        if confidence:
            state["confidence"] = confidence

        if not groundedness["grounded"]:
            # Flag-and-caveat rather than a second live model call (MVP
            # simplification -- see docs/ai_agent_implementation_plan.md Phase 5).
            state["answer"] = (
                f"{state.get('answer', '')}\n\n"
                "(Note: this answer may reference figures not directly confirmed by the data "
                "retrieved this turn -- treat with caution.)"
            )
            state["confidence"] = "low"

        span.update(output={
            "grounded": groundedness["grounded"], "threshold_violations": len(threshold_violations),
            "confidence": state.get("confidence"),
        })

    # Runs while agent/service.py's root trace span is still open (see
    # tracing.start_trace), so this always lands on that turn's trace --
    # previously called with no active span at all, which Langfuse silently
    # dropped ("No active span in current context" warning, confirmed live).
    tracing.score_trace("groundedness", 1.0 if groundedness["grounded"] else 0.0, comment=groundedness["reason"])
    return state
