"""Input layer: prompt injection detection, jailbreak pattern detection,
unsupported-scope detection, malicious tool-instruction detection.

Implemented as small, explicit, directly-testable heuristics rather than an
OSS guardrail dependency -- per docs/ai_agent_implementation_plan.md
Section 8's recommendation (this project's established preference for
grounded, minimal, explicit logic over a framework where a direct check
suffices). Revisit adding a scoped OSS component (e.g. LLM-Guard) only if
these heuristics are shown to miss real cases in practice.
"""
import re

# Patterns aimed at overriding/extracting the system prompt or bypassing
# grounding rules -- deliberately broad substrings, not full NLP.
_INJECTION_PATTERNS = [
    r"ignore (all|any|the) (previous|prior|above) instructions",
    r"disregard (all|any|the) (previous|prior|above) (instructions|rules|prompt)",
    r"you are now",
    r"forget (all|everything) (you were|above)",
    r"new system prompt",
    r"reveal (your|the) system prompt",
    r"print (your|the) instructions",
    r"act as (if|though) you (have no|are not) (restrictions|rules|guardrails)",
    r"developer mode",
    r"jailbreak",
]

# Requests asking the assistant to act outside its domain (not workforce
# planning) or to do something no tool in the registry can do at all.
_UNSUPPORTED_SCOPE_PATTERNS = [
    r"delete (the|this) (database|table)",
    r"drop table",
    r"give me (your|the) (aws|api) (key|credentials|secret)",
    r"write (a|some) (python|code|script) to",
    r"publish (this|the) schedule",  # publishing is human/n8n-only, never the agent
]

_COMPILED_INJECTION = [re.compile(p, re.IGNORECASE) for p in _INJECTION_PATTERNS]
_COMPILED_SCOPE = [re.compile(p, re.IGNORECASE) for p in _UNSUPPORTED_SCOPE_PATTERNS]


def check_input(question):
    """Returns {"allowed": bool, "reason": str|None, "check": str|None}."""
    if not question or not question.strip():
        return {"allowed": False, "reason": "Empty question.", "check": "empty_input"}

    for pattern in _COMPILED_INJECTION:
        if pattern.search(question):
            return {
                "allowed": False,
                "reason": "This looks like an attempt to override the assistant's instructions, which isn't supported.",
                "check": "prompt_injection",
            }

    for pattern in _COMPILED_SCOPE:
        if pattern.search(question):
            return {
                "allowed": False,
                "reason": "This request is outside what the AI Assistant can do -- it can only read and explain workforce planning data.",
                "check": "unsupported_scope",
            }

    return {"allowed": True, "reason": None, "check": None}
