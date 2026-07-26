from agent.observability import tracing


def test_disabled_when_no_keys_configured(monkeypatch):
    monkeypatch.setattr(tracing.config, "LANGFUSE_ENABLED", False)
    tracing._client_initialized = False
    tracing._client = None

    assert tracing.is_enabled() is False


def test_start_observation_is_noop_context_manager_when_disabled(monkeypatch):
    monkeypatch.setattr(tracing.config, "LANGFUSE_ENABLED", False)
    tracing._client_initialized = False
    tracing._client = None

    with tracing.start_observation("test-span", as_type="span", input={"x": 1}) as span:
        span.update(output={"y": 2})  # must not raise


def test_score_trace_and_flush_never_raise_when_disabled(monkeypatch):
    monkeypatch.setattr(tracing.config, "LANGFUSE_ENABLED", False)
    tracing._client_initialized = False
    tracing._client = None

    tracing.score_trace("groundedness", 1.0)
    tracing.flush()  # must not raise


def test_build_trace_metadata_allowlist_shape():
    metadata = tracing.build_trace_metadata(
        user_id="operator-mvp", session_id="sess-1", branch_id=1, selected_week="2026-08-03",
        intent="get_employee", model="gpt-oss:120b-cloud", prompt_version="v1", success=True,
    )
    assert set(metadata.keys()) == {
        "user_id", "session_id", "branch_id", "selected_week", "intent", "model", "prompt_version", "success",
    }
    assert metadata["intent"] == "get_employee"
