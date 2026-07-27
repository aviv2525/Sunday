"""Thin Langfuse wrapper -- isolated the same way ollama_client.py isolates
the model provider, so nothing else in the agent package imports the
langfuse SDK directly. If LANGFUSE_PUBLIC_KEY/SECRET_KEY are not configured,
every method is a no-op (never raises, never blocks local dev/tests on an
external service).

One `start_trace(...)` call per agent turn (agent/service.py) opens a
single `agent`-typed root observation for the whole run_turn() call --
every `start_observation(...)` call made by a node (guardrail/span/tool/
generation) while that root is still open nests underneath it instead of
starting its own disconnected trace, per Langfuse's "one trace per turn"
guidance (see fetched best-practices doc, observability/best-practices).

Fixed metadata allowlist attached to the trace root (per
docs/ai_agent_implementation_plan.md Section 7): user_id, session_id,
branch_id, selected_week, intent, model, prompt_version,
success_or_failure. Tool-call SPANS may carry richer, already-API-shaped
data (e.g. employee_id, twin scores) -- never a second, richer copy of raw
questionnaire answers or anything not already surfaced through an existing
API response.
"""
from contextlib import ExitStack

from agent import config

_client = None
_client_initialized = False


def _get_client():
    global _client, _client_initialized
    if _client_initialized:
        return _client
    _client_initialized = True
    if not config.LANGFUSE_ENABLED:
        _client = None
        return None
    try:
        from langfuse import Langfuse
        _client = Langfuse(
            public_key=config.LANGFUSE_PUBLIC_KEY,
            secret_key=config.LANGFUSE_SECRET_KEY,
            base_url=config.LANGFUSE_HOST,
            environment=config.LANGFUSE_ENVIRONMENT,
        )
    except Exception:  # noqa: BLE001 -- tracing must never block the agent
        _client = None
    return _client


class _NoopSpan:
    def update(self, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class _TraceHandle:
    """Wraps the propagate_attributes() + root-observation pair opened by
    start_trace() as a single context manager, so exiting it tears down
    both together. Only the *setup* (entering both) is guarded against
    Langfuse-side failures -- once inside the `with` block, an exception
    raised by the caller's own code propagates through __exit__ exactly as
    it would with a bare `with`, never swallowed here.
    """

    def __init__(self, stack, span):
        self._stack = stack
        self.span = span

    def update(self, **kwargs):
        self.span.update(**kwargs)

    def __enter__(self):
        return self.span

    def __exit__(self, *exc_info):
        return self._stack.__exit__(*exc_info)


def start_observation(name, as_type="span", input=None, metadata=None, **kwargs):
    """Context manager. Usage:

        with tracing.start_observation("tool_execution", as_type="tool", input=args) as span:
            ... do work ...
            span.update(output=result)

    Returns a no-op context manager if Langfuse isn't configured.
    """
    client = _get_client()
    if client is None:
        return _NoopSpan()
    try:
        return client.start_as_current_observation(name=name, as_type=as_type, input=input, metadata=metadata, **kwargs)
    except Exception:  # noqa: BLE001
        return _NoopSpan()


def start_trace(name, user_id=None, session_id=None, input=None, tags=None):
    """The one root observation per agent turn -- see module docstring.
    Call once per request (agent/service.py), around the whole run_turn()
    call, so every node's start_observation() nests under it instead of
    each becoming its own disconnected trace.
    """
    client = _get_client()
    if client is None:
        return _NoopSpan()
    try:
        from langfuse import propagate_attributes
        stack = ExitStack()
        stack.enter_context(propagate_attributes(user_id=user_id, session_id=session_id, tags=tags or []))
        span = stack.enter_context(client.start_as_current_observation(name=name, as_type="agent", input=input))
        return _TraceHandle(stack, span)
    except Exception:  # noqa: BLE001
        return _NoopSpan()


def get_trace_id():
    client = _get_client()
    if client is None:
        return None
    try:
        return client.get_current_trace_id()
    except Exception:  # noqa: BLE001
        return None


def get_trace_url(trace_id=None):
    client = _get_client()
    if client is None:
        return None
    try:
        return client.get_trace_url(trace_id=trace_id)
    except Exception:  # noqa: BLE001
        return None


def build_trace_metadata(user_id, session_id, branch_id, selected_week, intent, model=None, prompt_version=None, success=None):
    """The fixed, audited allowlist -- identifiers and labels only, never a
    raw business-data payload.
    """
    return {
        "user_id": user_id,
        "session_id": session_id,
        "branch_id": branch_id,
        "selected_week": selected_week,
        "intent": intent,
        "model": model,
        "prompt_version": prompt_version,
        "success": success,
    }


def score_trace(name, value, comment=None):
    client = _get_client()
    if client is None:
        return
    try:
        client.score_current_trace(name=name, value=value, comment=comment)
    except Exception:  # noqa: BLE001
        pass


def flush():
    client = _get_client()
    if client is None:
        return
    try:
        client.flush()
    except Exception:  # noqa: BLE001
        pass


def is_enabled():
    return _get_client() is not None
