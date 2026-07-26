import logging

from agent import config
from agent.guardrails import authorization_guardrails, tool_guardrails
from agent.observability import tracing

logger = logging.getLogger("agent.tool_execution")


def run(state):
    if state.get("blocked"):
        return state

    if not state.get("planned_tool_calls"):
        logger.info("Tool execution: no planned tool calls this turn (session=%s)", state.get("session_id"))

    for planned in state.get("planned_tool_calls", []):
        tool_name, args = planned["tool_name"], planned["args"]

        permission = authorization_guardrails.check_tool_permission(state["user_id"], tool_name)
        state["guardrail_events"].append({
            "layer": "authorization", "check": permission["check"], "decision": "allow" if permission["allowed"] else "reject",
            "reason": permission["reason"],
        })
        if not permission["allowed"]:
            state["tool_call_log"].append({"tool_name": tool_name, "args": args, "result": None, "error": permission["reason"]})
            continue

        branch_check = authorization_guardrails.check_branch_access(state["user_id"], args.get("branch_id") or state.get("branch_id"))
        state["guardrail_events"].append({
            "layer": "authorization", "check": branch_check["check"], "decision": "allow", "reason": None,
        })

        with tracing.start_observation(f"tool:{tool_name}", as_type="tool", input=args) as span:
            outcome = tool_guardrails.validate_and_execute(tool_name, args, config.AGENT_TOOL_TIMEOUT_SECONDS)
            span.update(output={"ok": outcome["ok"], "error": outcome.get("error")})

        if outcome["ok"]:
            state["tool_call_log"].append({
                "tool_name": tool_name, "args": args, "result": outcome["result"], "error": None,
                "activity_label": outcome.get("activity_label"),
            })
            logger.info(
                "Tool %s(%s) -> ok, result keys=%s",
                tool_name, args, list(outcome["result"].keys()) if isinstance(outcome["result"], dict) else type(outcome["result"]).__name__,
            )
        else:
            state["tool_call_log"].append({"tool_name": tool_name, "args": args, "result": None, "error": outcome["error"]})
            logger.warning("Tool %s(%s) -> FAILED: %s", tool_name, args, outcome["error"])

    return state
