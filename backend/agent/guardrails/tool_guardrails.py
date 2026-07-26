"""Tool layer: strict schemas, allowlisted tools, parameter validation,
timeouts, read/write separation.
"""
import concurrent.futures

from agent.tools.errors import ToolError, ToolNotFoundError, ToolValidationError
from agent.tools.registry import get_tool

_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="agent-tool")


def validate_and_execute(tool_name, args, timeout_seconds):
    """Runs the allowlisted tool with a hard timeout. Never raises past the
    caller -- every outcome (success, validation error, not-found, timeout,
    unexpected error) is a structured dict, mirroring
    ai_assistant_service.py's never-raises discipline.
    """
    spec = get_tool(tool_name)
    if spec is None:
        return {"ok": False, "error": f"Tool {tool_name!r} is not allowlisted.", "error_type": "not_allowlisted"}

    missing = [arg for arg in spec["required_args"] if arg not in args or args[arg] in (None, "")]
    if missing:
        return {"ok": False, "error": f"Missing required argument(s) for {tool_name}: {missing}", "error_type": "validation"}

    future = _EXECUTOR.submit(spec["fn"], **args)
    try:
        result = future.result(timeout=timeout_seconds)
        return {"ok": True, "result": result, "category": spec["category"], "activity_label": spec["activity_label"]}
    except concurrent.futures.TimeoutError:
        future.cancel()
        return {"ok": False, "error": f"Tool {tool_name} timed out after {timeout_seconds}s.", "error_type": "timeout"}
    except ToolNotFoundError as exc:
        return {"ok": False, "error": str(exc), "error_type": "not_found"}
    except ToolValidationError as exc:
        return {"ok": False, "error": str(exc), "error_type": "validation"}
    except ToolError as exc:
        return {"ok": False, "error": str(exc), "error_type": "tool_error"}
    except Exception as exc:  # noqa: BLE001 -- a tool crashing must never crash the agent
        return {"ok": False, "error": f"Unexpected error in {tool_name}: {exc}", "error_type": "unexpected"}
