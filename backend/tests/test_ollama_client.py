"""Tests for services/ollama_client.py -- the only module that talks to a
local Ollama server. requests is monkeypatched throughout so these tests
never require a real Ollama process and never make a real network call.
"""
import requests

from services import ollama_client as svc


class _FakeResponse:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json_data = json_data or {}
        self.text = text

    def json(self):
        return self._json_data


def test_check_availability_success(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: _FakeResponse(200, {"version": "0.32.1"}))
    result = svc.check_availability()
    assert result["ok"] is True
    assert result["version"] == "0.32.1"


def test_check_availability_connection_refused_never_raises(monkeypatch):
    def _raise(*a, **k):
        raise requests.exceptions.ConnectionError("refused")
    monkeypatch.setattr(requests, "get", _raise)
    result = svc.check_availability()
    assert result["ok"] is False
    assert "Could not connect" in result["reason"]


def test_check_availability_timeout_never_raises(monkeypatch):
    def _raise(*a, **k):
        raise requests.exceptions.Timeout("slow")
    monkeypatch.setattr(requests, "get", _raise)
    result = svc.check_availability()
    assert result["ok"] is False
    assert "did not respond" in result["reason"]


def test_check_availability_non_200(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: _FakeResponse(500))
    result = svc.check_availability()
    assert result["ok"] is False
    assert "500" in result["reason"]


def test_chat_success_returns_content_and_latency(monkeypatch):
    monkeypatch.setattr(
        requests, "post",
        lambda *a, **k: _FakeResponse(200, {"message": {"content": "hello"}, "eval_count": 12}),
    )
    result = svc.chat([{"role": "user", "content": "hi"}])
    assert result["ok"] is True
    assert result["content"] == "hello"
    assert result["eval_count"] == 12
    assert isinstance(result["latency_ms"], float)


def test_chat_connection_refused_never_raises(monkeypatch):
    def _raise(*a, **k):
        raise requests.exceptions.ConnectionError("refused")
    monkeypatch.setattr(requests, "post", _raise)
    result = svc.chat([{"role": "user", "content": "hi"}])
    assert result["ok"] is False
    assert "Could not connect" in result["reason"]


def test_chat_timeout_never_raises(monkeypatch):
    def _raise(*a, **k):
        raise requests.exceptions.Timeout("slow")
    monkeypatch.setattr(requests, "post", _raise)
    result = svc.chat([{"role": "user", "content": "hi"}])
    assert result["ok"] is False
    assert "did not respond" in result["reason"]


def test_chat_empty_content_is_a_failure(monkeypatch):
    monkeypatch.setattr(requests, "post", lambda *a, **k: _FakeResponse(200, {"message": {"content": ""}}))
    result = svc.chat([{"role": "user", "content": "hi"}])
    assert result["ok"] is False
    assert "empty" in result["reason"]


def test_chat_non_200_never_raises(monkeypatch):
    monkeypatch.setattr(requests, "post", lambda *a, **k: _FakeResponse(404, text="model not found"))
    result = svc.chat([{"role": "user", "content": "hi"}])
    assert result["ok"] is False
    assert "404" in result["reason"]


def test_chat_unexpected_exception_never_raises(monkeypatch):
    def _raise(*a, **k):
        raise ValueError("something weird")
    monkeypatch.setattr(requests, "post", _raise)
    result = svc.chat([{"role": "user", "content": "hi"}])
    assert result["ok"] is False
    assert "something weird" in result["reason"]


# ---------------------------------------------------------------------------
# Mode routing (Step 17 Phase 1): local / cloud / auto
# ---------------------------------------------------------------------------

def test_chat_mode_local_only_calls_local_model(monkeypatch):
    requested_models = []

    def _fake_post(url, json=None, timeout=None):
        requested_models.append(json["model"])
        return _FakeResponse(200, {"message": {"content": "hi from local"}})

    monkeypatch.setattr(requests, "post", _fake_post)
    result = svc.chat([{"role": "user", "content": "hi"}], mode="local")

    assert result["ok"] is True
    assert result["mode"] == "local"
    assert result["fallback_used"] is False
    assert requested_models == [svc.OLLAMA_LOCAL_MODEL]


def test_chat_mode_cloud_only_calls_cloud_model(monkeypatch):
    requested_models = []

    def _fake_post(url, json=None, timeout=None):
        requested_models.append(json["model"])
        return _FakeResponse(200, {"message": {"content": "hi from cloud"}})

    monkeypatch.setattr(requests, "post", _fake_post)
    result = svc.chat([{"role": "user", "content": "hi"}], mode="cloud")

    assert result["ok"] is True
    assert result["mode"] == "cloud"
    assert result["fallback_used"] is False
    assert requested_models == [svc.OLLAMA_CLOUD_MODEL]


def test_chat_mode_auto_succeeds_on_cloud_without_fallback(monkeypatch):
    requested_models = []

    def _fake_post(url, json=None, timeout=None):
        requested_models.append(json["model"])
        return _FakeResponse(200, {"message": {"content": "cloud answer"}})

    monkeypatch.setattr(requests, "post", _fake_post)
    result = svc.chat([{"role": "user", "content": "hi"}], mode="auto")

    assert result["ok"] is True
    assert result["mode"] == "cloud"
    assert result["fallback_used"] is False
    assert requested_models == [svc.OLLAMA_CLOUD_MODEL]


def test_chat_mode_auto_falls_back_to_local_when_cloud_fails(monkeypatch):
    requested_models = []

    def _fake_post(url, json=None, timeout=None):
        requested_models.append(json["model"])
        if json["model"] == svc.OLLAMA_CLOUD_MODEL:
            return _FakeResponse(500, text="cloud unavailable")
        return _FakeResponse(200, {"message": {"content": "local fallback answer"}})

    monkeypatch.setattr(requests, "post", _fake_post)
    result = svc.chat([{"role": "user", "content": "hi"}], mode="auto")

    assert result["ok"] is True
    assert result["content"] == "local fallback answer"
    assert result["mode"] == "local"
    assert result["fallback_used"] is True
    assert requested_models == [svc.OLLAMA_CLOUD_MODEL, svc.OLLAMA_LOCAL_MODEL]


def test_chat_mode_auto_reports_both_failures_when_both_fail(monkeypatch):
    def _fake_post(url, json=None, timeout=None):
        return _FakeResponse(500, text=f"{json['model']} unavailable")

    monkeypatch.setattr(requests, "post", _fake_post)
    result = svc.chat([{"role": "user", "content": "hi"}], mode="auto")

    assert result["ok"] is False
    assert result["mode"] == "local"
    assert result["fallback_used"] is True
    assert "cloud failed" in result["reason"]
    assert "local fallback also failed" in result["reason"]


def test_chat_never_surfaces_thinking_field_as_content(monkeypatch):
    monkeypatch.setattr(
        requests, "post",
        lambda *a, **k: _FakeResponse(200, {"message": {"content": "final answer", "thinking": "scratch reasoning"}}),
    )
    result = svc.chat([{"role": "user", "content": "hi"}], mode="cloud")

    assert result["ok"] is True
    assert result["content"] == "final answer"
    assert "thinking" not in result
    assert "scratch reasoning" not in result["content"]


def test_check_availability_includes_mode(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: _FakeResponse(200, {"version": "0.32.1"}))
    result = svc.check_availability()
    assert result["mode"] == svc.OLLAMA_MODE
