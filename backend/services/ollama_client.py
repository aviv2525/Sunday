"""HTTP client for Ollama, local or cloud (Step 16 / Step 17 Phase 1).

This is the ONLY module in the codebase that talks to Ollama. Both modes go
through the SAME local Ollama daemon and base URL (http://localhost:11434
by default) -- there is no separate cloud endpoint or extra credential to
configure. "Cloud mode" means asking the local daemon for a `-cloud`-suffixed
model (e.g. `gpt-oss:120b-cloud`); the daemon transparently proxies that
request to Ollama's own cloud inference service using this machine's signed-in
Ollama account, and the response comes back through the same /api/chat call.
"Local mode" asks the daemon for a genuinely-on-disk model (e.g.
llama3.1:latest, ~4.9GB, Q4_K_M) that runs entirely on this machine's CPU.

Provider routing lives entirely in this module (OLLAMA_MODE=local|cloud|auto)
so every caller (ai_assistant_service.py) stays agnostic to which provider
actually served a given request -- it only sees the returned "mode" field.

Never raises. Every failure mode (connection refused, timeout, non-200
response, model not found) is caught and returned as a structured
{"ok": False, "reason": ...} result -- callers must never crash the
application because a provider happens to be unavailable.

Measured this session: llama3.1:latest is CPU-only on this machine (`ollama
ps` shows size_vram: 0) and takes ~25-60s for a real, full-context question.
gpt-oss:120b-cloud, verified via a direct /api/chat call, answers a trivial
prompt in ~1.6s -- dramatically faster since Ollama's cloud infrastructure
runs it on real GPU hardware. This is why OLLAMA_MODE defaults to "cloud".

gpt-oss:120b-cloud's response also includes a message.thinking field (chain-
of-thought scratch reasoning, separate from the final answer). Only
message.content is ever read as the answer -- message.thinking must never be
surfaced to a user or treated as the response.
"""
import os
import time

import requests

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_LOCAL_MODEL = os.getenv("OLLAMA_LOCAL_MODEL", os.getenv("OLLAMA_MODEL", "llama3.1:latest"))
OLLAMA_CLOUD_MODEL = os.getenv("OLLAMA_CLOUD_MODEL", "gpt-oss:120b-cloud")
OLLAMA_MODE = os.getenv("OLLAMA_MODE", "cloud")

# 120s comfortably covers both a local cold-start (model load + a full-context
# prompt measured this session at ~62s) and the common warm case (~25-30s);
# cloud requests finish in a few seconds and never approach this ceiling.
DEFAULT_TIMEOUT_SECONDS = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "120"))

_MODEL_BY_MODE = {"local": OLLAMA_LOCAL_MODEL, "cloud": OLLAMA_CLOUD_MODEL}


def check_availability(timeout_seconds=5):
    """Real, cheap reachability check (no inference) -- safe to call on
    every page load, unlike a real LLM invocation. Both modes are served by
    the same daemon, so this check is mode-independent; the resolved mode is
    included so the frontend's status badge can label itself correctly.
    """
    try:
        response = requests.get(f"{OLLAMA_BASE_URL}/api/version", timeout=timeout_seconds)
        if response.status_code != 200:
            return {"ok": False, "reason": f"Ollama responded with HTTP {response.status_code}", "mode": OLLAMA_MODE}
        return {
            "ok": True, "version": response.json().get("version"), "mode": OLLAMA_MODE,
            "model": OLLAMA_CLOUD_MODEL if OLLAMA_MODE == "cloud" else OLLAMA_LOCAL_MODEL,
        }
    except requests.exceptions.ConnectionError:
        return {"ok": False, "reason": f"Could not connect to Ollama at {OLLAMA_BASE_URL} -- is it running?", "mode": OLLAMA_MODE}
    except requests.exceptions.Timeout:
        return {"ok": False, "reason": "Ollama did not respond in time", "mode": OLLAMA_MODE}
    except Exception as exc:  # noqa: BLE001 -- this check's whole purpose is to never raise
        return {"ok": False, "reason": str(exc), "mode": OLLAMA_MODE}


def _chat_once(messages, model, timeout_seconds):
    """One real HTTP call to /api/chat for a specific model. Never raises.

    Returns {"ok": True, "content", "model", "latency_ms", "eval_count",
    "prompt_eval_count"} or {"ok": False, "reason", "latency_ms"}.
    """
    started = time.monotonic()
    try:
        response = requests.post(
            f"{OLLAMA_BASE_URL}/api/chat",
            json={"model": model, "messages": messages, "stream": False},
            timeout=timeout_seconds,
        )
        latency_ms = round((time.monotonic() - started) * 1000, 1)

        if response.status_code != 200:
            return {"ok": False, "reason": f"Ollama responded with HTTP {response.status_code}: {response.text[:300]}", "latency_ms": latency_ms}

        data = response.json()
        # Only message.content is ever the answer -- message.thinking (present
        # on gpt-oss:120b-cloud responses) is scratch reasoning, never surfaced.
        content = data.get("message", {}).get("content", "")
        if not content:
            return {"ok": False, "reason": "Ollama returned an empty response", "latency_ms": latency_ms}

        return {
            "ok": True, "content": content, "model": model, "latency_ms": latency_ms,
            "eval_count": data.get("eval_count"), "prompt_eval_count": data.get("prompt_eval_count"),
        }
    except requests.exceptions.ConnectionError:
        return {"ok": False, "reason": f"Could not connect to Ollama at {OLLAMA_BASE_URL} -- is it running?", "latency_ms": round((time.monotonic() - started) * 1000, 1)}
    except requests.exceptions.Timeout:
        return {"ok": False, "reason": f"Ollama did not respond within {timeout_seconds}s", "latency_ms": round((time.monotonic() - started) * 1000, 1)}
    except Exception as exc:  # noqa: BLE001 -- this client's whole purpose is to never raise
        return {"ok": False, "reason": str(exc), "latency_ms": round((time.monotonic() - started) * 1000, 1)}


def chat(messages, mode=None, timeout_seconds=None):
    """messages: [{"role": "system"|"user"|"assistant", "content": str}, ...]
    mode: "local" | "cloud" | "auto" | None (None -> OLLAMA_MODE).

    "local"/"cloud" call that provider only. "auto" tries cloud first (fast)
    and falls back to local only if cloud fails, so a real Ollama Cloud
    outage still leaves the assistant usable (slowly) rather than dead.

    Returns {"ok": True, "content", "model", "mode", "fallback_used",
    "latency_ms", "eval_count", "prompt_eval_count"} on success, or
    {"ok": False, "reason", "mode", "fallback_used", "latency_ms"} on
    failure -- never raises.
    """
    mode = mode or OLLAMA_MODE
    timeout_seconds = timeout_seconds or DEFAULT_TIMEOUT_SECONDS

    if mode in ("local", "cloud"):
        result = _chat_once(messages, _MODEL_BY_MODE[mode], timeout_seconds)
        result["mode"] = mode
        result["fallback_used"] = False
        return result

    # mode == "auto": cloud first, local fallback on any failure.
    cloud_result = _chat_once(messages, OLLAMA_CLOUD_MODEL, timeout_seconds)
    if cloud_result["ok"]:
        cloud_result["mode"] = "cloud"
        cloud_result["fallback_used"] = False
        return cloud_result

    local_result = _chat_once(messages, OLLAMA_LOCAL_MODEL, timeout_seconds)
    local_result["mode"] = "local"
    local_result["fallback_used"] = True
    if not local_result["ok"]:
        local_result["reason"] = f"cloud failed ({cloud_result['reason']}); local fallback also failed ({local_result['reason']})"
    return local_result
