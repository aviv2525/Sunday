"""Tests for services/ai_assistant_service.py, the orchestration layer
tying ollama_client.py and ai_context_builder.py together. ollama_client
is monkeypatched throughout -- these tests verify prompt/context wiring
and the never-crash contract, not real local-model inference (that's
covered by manual end-to-end verification with the real Ollama server).
"""
from services import ai_assistant_service as svc


def test_empty_question_returns_fallback_without_calling_ollama(monkeypatch):
    called = []
    monkeypatch.setattr(svc.ollama_client, "chat", lambda *a, **k: called.append(1) or {"ok": True, "content": "x", "model": "m", "latency_ms": 1.0})
    result = svc.ask("   ")
    assert result["ok"] is False
    assert called == []


def test_unknown_employee_returns_fallback_not_crash(employee_repo, digital_twin_repo):
    result = svc.ask("Explain this employee", context_type="employee", context_id=99999,
                      employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)
    assert result["ok"] is False
    assert result["answer"] is None
    assert "not found" in result["reason"]


def test_employee_missing_context_id_returns_fallback(employee_repo, digital_twin_repo):
    result = svc.ask("Explain this employee", context_type="employee", context_id=None,
                      employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)
    assert result["ok"] is False


def test_ollama_unavailable_returns_friendly_fallback_not_crash(monkeypatch):
    monkeypatch.setattr(svc.ai_context_builder, "build_context", lambda *a, **k: "fake platform context")
    monkeypatch.setattr(svc.ollama_client, "chat", lambda *a, **k: {"ok": False, "reason": "Could not connect to Ollama -- is it running?", "latency_ms": 5.0})

    result = svc.ask("Summarize the platform")
    assert result["ok"] is False
    assert "Could not connect" in result["reason"]
    assert result["answer"] is None


def test_successful_ask_returns_real_context_and_answer(monkeypatch, employee_repo, digital_twin_repo):
    employee_repo.create({
        "employee_id": 9901, "full_name": "Real Employee", "gender": "Female", "age": 27,
        "role": "employee", "branch_id": 1, "branch_city": "Haifa", "tenure_months": 8, "status": "active",
    })
    digital_twin_repo.create({
        "employee_id": 9901, "sales_readiness_score": 70.0, "customer_service_score": 70.0, "reliability_score": 70.0,
        "teamwork_score": 70.0, "initiative_score": 70.0, "availability_score": 70.0,
        "retention_intent_score": 70.0, "physical_readiness_score": 70.0,
        "overall_twin_score": 70.0, "profile_confidence": 0.8, "twin_version": 1,
    })

    captured_messages = {}

    def _fake_chat(messages, **kwargs):
        captured_messages["messages"] = messages
        return {"ok": True, "content": "Real Employee looks solid.", "model": "llama3.1:latest", "latency_ms": 1200.5, "eval_count": 40}

    monkeypatch.setattr(svc.ollama_client, "chat", _fake_chat)

    result = svc.ask(
        "Explain this employee's Digital Twin", context_type="employee", context_id=9901,
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
    )

    assert result["ok"] is True
    assert result["answer"] == "Real Employee looks solid."
    assert result["model"] == "llama3.1:latest"
    assert "Real Employee" in result["context_summary"]
    assert result["latency_ms"] == 1200.5

    system_message = captured_messages["messages"][0]
    assert system_message["role"] == "system"
    assert "Real Employee" in system_message["content"]
    assert captured_messages["messages"][-1] == {"role": "user", "content": "Explain this employee's Digital Twin"}


def test_conversation_history_is_forwarded_in_order(monkeypatch):
    monkeypatch.setattr(svc.ai_context_builder, "build_context", lambda *a, **k: "fake platform context")
    captured = {}

    def _fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return {"ok": True, "content": "ok", "model": "llama3.1:latest", "latency_ms": 1.0, "eval_count": 1}

    monkeypatch.setattr(svc.ollama_client, "chat", _fake_chat)

    history = [{"role": "user", "content": "first question"}, {"role": "assistant", "content": "first answer"}]
    svc.ask("second question", conversation_history=history)

    messages = captured["messages"]
    assert messages[1] == {"role": "user", "content": "first question"}
    assert messages[2] == {"role": "assistant", "content": "first answer"}
    assert messages[3] == {"role": "user", "content": "second question"}


def test_malformed_history_entries_are_skipped(monkeypatch):
    monkeypatch.setattr(svc.ai_context_builder, "build_context", lambda *a, **k: "fake platform context")
    captured = {}

    def _fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return {"ok": True, "content": "ok", "model": "llama3.1:latest", "latency_ms": 1.0, "eval_count": 1}

    monkeypatch.setattr(svc.ollama_client, "chat", _fake_chat)

    history = [{"role": "system", "content": "should be dropped"}, {"role": "user", "content": ""}]
    svc.ask("real question", conversation_history=history)

    messages = captured["messages"]
    # only the system prompt + the final user question should remain
    assert len(messages) == 2
    assert messages[-1] == {"role": "user", "content": "real question"}


def test_ask_passes_mode_and_fallback_used_through_on_success(monkeypatch):
    monkeypatch.setattr(svc.ai_context_builder, "build_context", lambda *a, **k: "fake platform context")
    monkeypatch.setattr(svc.ollama_client, "chat", lambda *a, **k: {
        "ok": True, "content": "cloud answer", "model": "gpt-oss:120b-cloud",
        "mode": "cloud", "fallback_used": False, "latency_ms": 1600.0, "eval_count": 10,
    })

    result = svc.ask("Summarize the platform")
    assert result["ok"] is True
    assert result["mode"] == "cloud"
    assert result["fallback_used"] is False


def test_ask_passes_fallback_used_true_when_auto_mode_fell_back(monkeypatch):
    monkeypatch.setattr(svc.ai_context_builder, "build_context", lambda *a, **k: "fake platform context")
    monkeypatch.setattr(svc.ollama_client, "chat", lambda *a, **k: {
        "ok": True, "content": "local fallback answer", "model": "llama3.1:latest",
        "mode": "local", "fallback_used": True, "latency_ms": 28000.0, "eval_count": 40,
    })

    result = svc.ask("Summarize the platform")
    assert result["ok"] is True
    assert result["mode"] == "local"
    assert result["fallback_used"] is True


def test_ask_success_defaults_mode_fields_when_ollama_client_omits_them(monkeypatch):
    """Backward compatibility: a mock/older ollama_client.chat() that doesn't
    return mode/fallback_used must not crash ask()."""
    monkeypatch.setattr(svc.ai_context_builder, "build_context", lambda *a, **k: "fake platform context")
    monkeypatch.setattr(svc.ollama_client, "chat", lambda *a, **k: {
        "ok": True, "content": "ok", "model": "llama3.1:latest", "latency_ms": 1.0,
    })

    result = svc.ask("Summarize the platform")
    assert result["ok"] is True
    assert result["mode"] is None
    assert result["fallback_used"] is False


def test_status_reflects_real_ollama_client_check(monkeypatch):
    monkeypatch.setattr(svc.ollama_client, "check_availability", lambda **k: {"ok": True, "version": "0.32.1", "model": "llama3.1:latest"})
    result = svc.status()
    assert result["ok"] is True
    assert result["model"] == "llama3.1:latest"
