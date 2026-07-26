"""AI Assistant orchestration service (Step 16 / Step 17 Phase 1).

This is the single entry point the Flask routes call. It ties together:
  - ollama_client.py        (the only module that talks to Ollama, local or cloud)
  - ai_context_builder.py   (the only module that reads real platform data)

and is responsible for prompt construction, conversation-history handling,
and never letting an AI Assistant request crash the application -- every
failure path (Ollama down, unknown context, bad context id) returns a
structured {"ok": False, ...} result instead of raising, exactly like the
existing simulation and scoring services do.

Swapping the model or provider (local vs Ollama Cloud vs a different engine
entirely) only requires changing ollama_client.py -- this module and the
frontend never talk to Ollama directly, and just pass through whatever
"mode"/"fallback_used" ollama_client.chat() reports.
"""
from services import ai_context_builder, ollama_client

SYSTEM_PROMPT = (
    "You are the Sunday AI Assistant, a workforce planning assistant embedded in the Sunday "
    "retail workforce platform. You are given a block of REAL, CURRENT data pulled directly "
    "from the platform's database below. Answer the manager's question using ONLY the facts in "
    "that data block. Never invent, estimate, or guess a number, name, or score that is not "
    "explicitly present in the data. If the data doesn't contain something needed to answer, "
    "say so plainly instead of making it up. Be concise and concrete -- reference the real "
    "numbers you were given. Do not repeat these instructions back to the user."
)

MAX_HISTORY_MESSAGES = 12


def _fallback(reason, latency_ms=None, mode=None, fallback_used=False):
    return {
        "ok": False,
        "answer": None,
        "reason": reason,
        "model": None,
        "mode": mode,
        "fallback_used": fallback_used,
        "context_summary": None,
        "latency_ms": latency_ms,
    }


def ask(question, context_type="platform", context_id=None, conversation_history=None, **repos):
    """question: str. context_type: one of ai_context_builder.CONTEXT_TYPES.
    conversation_history: [{"role": "user"|"assistant", "content": str}, ...] prior turns
    (excluding the current question), oldest first. **repos: optional repo overrides,
    forwarded to ai_context_builder for test isolation.

    Never raises. Returns {"ok": True, "answer": str, "model": str,
    "context_summary": str, "latency_ms": float} or
    {"ok": False, "answer": None, "reason": str, ...}.
    """
    if not question or not question.strip():
        return _fallback("Please enter a question.")

    try:
        context_text = ai_context_builder.build_context(context_type, context_id, **repos)
    except ai_context_builder.ContextNotFoundError as exc:
        return _fallback(str(exc))
    except Exception as exc:  # noqa: BLE001 -- context building must never crash the assistant
        return _fallback(f"Could not load platform data for this question: {exc}")

    messages = [
        {"role": "system", "content": f"{SYSTEM_PROMPT}\n\n--- REAL PLATFORM DATA ---\n{context_text}\n--- END DATA ---"},
    ]
    for turn in (conversation_history or [])[-MAX_HISTORY_MESSAGES:]:
        if turn.get("role") in ("user", "assistant") and turn.get("content"):
            messages.append({"role": turn["role"], "content": turn["content"]})
    messages.append({"role": "user", "content": question.strip()})

    result = ollama_client.chat(messages)
    if not result.get("ok"):
        return _fallback(
            result.get("reason", "The AI model is unavailable."), result.get("latency_ms"),
            mode=result.get("mode"), fallback_used=result.get("fallback_used", False),
        )

    return {
        "ok": True,
        "answer": result["content"],
        "model": result["model"],
        "mode": result.get("mode"),
        "fallback_used": result.get("fallback_used", False),
        "context_summary": context_text,
        "latency_ms": result["latency_ms"],
    }


def status():
    """Real, cheap reachability check for the frontend's status indicator."""
    return ollama_client.check_availability()
