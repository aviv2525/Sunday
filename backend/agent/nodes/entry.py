from agent.guardrails import input_guardrails
from agent.observability import tracing


def run(state):
    guardrail_result = input_guardrails.check_input(state["question"])
    state["guardrail_events"].append({
        "layer": "input", "check": guardrail_result["check"], "decision": "allow" if guardrail_result["allowed"] else "reject",
        "reason": guardrail_result["reason"],
    })
    if not guardrail_result["allowed"]:
        state["blocked"] = True
        state["block_reason"] = guardrail_result["reason"]
        state["answer"] = guardrail_result["reason"]
    return state
