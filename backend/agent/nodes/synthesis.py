"""Response Synthesis: the only LLM call in the MVP graph. Turns this
turn's tool outputs into prose -- must never state a fact the tool results
don't contain (enforced afterward by the Evaluation node's groundedness
check, not just by prompt wording).
"""
import logging

from agent.observability import tracing
from agent.providers.ollama_provider import OllamaProvider

logger = logging.getLogger("agent.synthesis")

SYSTEM_PROMPT = (
    "You are the Sunday AI Assistant, an intelligent workforce planning agent for a retail "
    "workforce platform -- not a generic chatbot. You help branch managers understand "
    "employees, Digital Twins, Employee Chemistry, schedules, and simulations. "
    "Answer using ONLY the tool results provided below, which were just retrieved live from "
    "the platform's database. Never invent an employee, score, name, or figure that isn't "
    "explicitly present in this data. If no tools were called or a tool failed, say plainly "
    "what you'd need (e.g. an employee id, a schedule id, a branch and week) to answer, "
    "instead of guessing. You never generate or publish schedules yourself -- you only explain "
    "what the deterministic Planning Engine already produced.\n\n"
    "Formatting rules -- answers are rendered as Markdown in a chat UI, so use real structure, "
    "not a wall of prose:\n"
    "- Use a short bold headline or a level-3 heading (###) to open when the answer covers more "
    "than one point.\n"
    "- Use a Markdown table whenever you present two or more employees/records side by side "
    "(columns like Employee, Branch, Role, Score) -- this is almost always the right format for "
    "ranking/comparison questions.\n"
    "- Use bullet points for lists of distinct facts or recommendations, not run-on sentences.\n"
    "- Bold the specific number/name that answers the question.\n"
    "- Keep prose between structured elements short -- 1-2 sentences, not paragraphs.\n"
    "- Never pad the answer with filler like \"I hope this helps\" or restating the question."
)


def _format_tool_results(tool_call_log):
    if not tool_call_log:
        return "(No tools were called this turn -- nothing was retrieved.)"
    parts = []
    for call in tool_call_log:
        if call.get("error"):
            parts.append(f"Tool {call['tool_name']}({call['args']}) failed: {call['error']}")
        else:
            parts.append(f"Tool {call['tool_name']}({call['args']}) returned: {call['result']}")
    return "\n\n".join(parts)


def run(state, provider=None, prompt_version="v1"):
    if state.get("blocked"):
        return state

    provider = provider or OllamaProvider()
    context_block = _format_tool_results(state["tool_call_log"])
    logger.info(
        "Synthesis: session=%s tool_call_count=%d context_chars=%d",
        state.get("session_id"), len(state["tool_call_log"]), len(context_block),
    )
    messages = [
        {"role": "system", "content": f"{SYSTEM_PROMPT}\n\n--- TOOL RESULTS ---\n{context_block}\n--- END TOOL RESULTS ---"},
        {"role": "user", "content": state["question"]},
    ]

    with tracing.start_observation("generate-response", as_type="generation", input=messages) as span:
        result = provider.chat(messages)
        usage_details = {
            key: value
            for key, value in {"input": result.get("prompt_eval_count"), "output": result.get("eval_count")}.items()
            if value is not None
        }
        span.update(
            output=result.get("content") if result.get("ok") else result.get("reason"),
            model=result.get("model"),
            usage_details=usage_details or None,
        )

    if not result.get("ok"):
        state["answer"] = f"The AI model is unavailable right now: {result.get('reason')}"
        state["confidence"] = "low"
        state["model"] = None
        state["mode"] = result.get("mode")
        return state

    state["answer"] = result["content"]
    state["model"] = result.get("model")
    state["mode"] = result.get("mode")
    state["prompt_version"] = prompt_version
    return state
