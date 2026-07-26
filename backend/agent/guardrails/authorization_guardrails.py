"""Authorization layer: user identity, branch access, employee visibility,
tool permissions.

Blocked on a real gap, documented rather than silently designed around:
docs/ai_agent_implementation_plan.md Section 1.5 found zero authentication/
authorization mechanism anywhere in this backend (grep across app.py for
password/auth/token/session returned no matches). Until real identity
exists, every request is attributed to config.DEFAULT_OPERATOR_USER_ID, and
this layer enforces the one rule that IS meaningful today: only tools in
the registry may be called, and every tool call must belong to a known,
non-empty user_id. Branch/employee-visibility scoping is a no-op pass-through
for the single-operator MVP -- this is a stand-in, not a real multi-tenant
authorization system, and is called out again in the final report.
"""
from agent.tools.registry import is_allowed


def check_tool_permission(user_id, tool_name):
    if not user_id:
        return {"allowed": False, "reason": "No user identity on this session.", "check": "missing_identity"}
    if not is_allowed(tool_name):
        return {"allowed": False, "reason": f"Tool {tool_name!r} is not in the allowlist.", "check": "tool_not_allowlisted"}
    return {"allowed": True, "reason": None, "check": None}


def check_branch_access(user_id, branch_id):
    """MVP stand-in: every operator has access to every branch (no real
    multi-tenant branch ownership exists yet). Always returns allowed, but
    exists as an explicit call site so a real check can be dropped in here
    later without touching any node.
    """
    return {"allowed": True, "reason": None, "check": "branch_access_mvp_stub"}
