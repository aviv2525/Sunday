from agent.providers.ollama_provider import OllamaProvider
from services import ollama_client


def test_chat_delegates_to_ollama_client(monkeypatch):
    captured = {}

    def fake_chat(messages, mode=None, timeout_seconds=None):
        captured["messages"] = messages
        captured["mode"] = mode
        return {"ok": True, "content": "hi", "model": "gpt-oss:120b-cloud", "mode": "cloud", "latency_ms": 5.0, "eval_count": 3}

    monkeypatch.setattr(ollama_client, "chat", fake_chat)

    provider = OllamaProvider(mode="cloud")
    result = provider.chat([{"role": "user", "content": "test"}])

    assert result["ok"] is True
    assert result["model"] == "gpt-oss:120b-cloud"
    assert captured["mode"] == "cloud"


def test_chat_never_raises_on_failure(monkeypatch):
    def fake_chat(messages, mode=None, timeout_seconds=None):
        return {"ok": False, "reason": "connection refused", "mode": "cloud", "latency_ms": 1.0}

    monkeypatch.setattr(ollama_client, "chat", fake_chat)

    provider = OllamaProvider()
    result = provider.chat([{"role": "user", "content": "test"}])
    assert result["ok"] is False
    assert "reason" in result


def test_status_delegates_to_check_availability(monkeypatch):
    monkeypatch.setattr(ollama_client, "check_availability", lambda timeout_seconds=5: {"ok": True, "mode": "cloud", "model": "gpt-oss:120b-cloud"})
    provider = OllamaProvider()
    result = provider.status()
    assert result["ok"] is True
