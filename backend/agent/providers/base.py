"""Model provider interface. Every LLM-calling node (Response Synthesis in
the MVP graph) calls this interface, never a provider SDK directly -- the
same isolation ollama_client.py already provides for the rest of the app,
generalized so a Bedrock/Claude/GPT/Gemini adapter can be dropped in later
without touching the graph, nodes, or prompts (docs/ai_agent_technical_design.md
Section 10).
"""
from abc import ABC, abstractmethod


class ModelProvider(ABC):
    @abstractmethod
    def chat(self, messages, timeout_seconds=None):
        """messages: [{"role": "system"|"user"|"assistant", "content": str}, ...]

        Returns {"ok": True, "content": str, "model": str, "mode": str,
        "latency_ms": float, "eval_count": int|None} on success, or
        {"ok": False, "reason": str, "mode": str, "latency_ms": float} on
        failure. Never raises -- mirrors ollama_client.chat()'s contract.
        """
        raise NotImplementedError
