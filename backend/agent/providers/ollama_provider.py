"""Thin adapter delegating to the existing, unmodified services/ollama_client.py
-- proves the provider abstraction costs nothing against the current setup.
Defaults to OLLAMA_MODE=cloud (gpt-oss:120b-cloud), which is this project's
existing default and the model selected for this milestone (see the final
report: verified reachable, ~1-2s latency vs. ~25-60s for the local model).
"""
from services import ollama_client

from agent.providers.base import ModelProvider


class OllamaProvider(ModelProvider):
    def __init__(self, mode=None, timeout_seconds=None):
        self.mode = mode
        self.timeout_seconds = timeout_seconds

    def chat(self, messages, timeout_seconds=None):
        return ollama_client.chat(messages, mode=self.mode, timeout_seconds=timeout_seconds or self.timeout_seconds)

    def status(self):
        return ollama_client.check_availability()
