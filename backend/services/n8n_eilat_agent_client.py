"""HTTP client for the branch specialist agents' shared n8n router webhook.

This is a deliberately separate, explicitly-triggered path -- it is never
called by the LangGraph agent (agent/graph.py) and has no automatic routing
or intent classification of its own. The frontend only reaches this when the
user selects a branch agent (Eilat / Jerusalem / Beer Sheva) in the assistant
selector (see AgentChat.jsx). A single n8n workflow ("agent-router") serves
all three branches -- which specialist answers is decided by n8n itself,
based on an "@<agent>" prefix in the "question" field of the request body,
e.g. {"question": "@eilat hello"}. This module builds that prefix; callers
pass the raw, un-prefixed question plus which agent it's for.

Config vars are still named N8N_EILAT_AGENT_* (see agent/config.py) for
backward compatibility with existing .env files, even though the webhook now
routes all three branches, not just Eilat -- there is only one shared
webhook URL/timeout/SSL setting to configure.

Same never-raise convention as services/ollama_client.py: every failure mode
(disabled, unconfigured, connection refused, timeout, non-200 response,
non-JSON body, missing output/answer field) is caught and returned as a
structured {"ok": False, "reason": ...} result -- callers must never crash
the application because n8n happens to be unavailable, unconfigured, or
returns something unexpected.
"""
import logging
import warnings
from contextlib import nullcontext

import requests
from urllib3.exceptions import InsecureRequestWarning

from agent import config

logger = logging.getLogger("agent.branch_agent")

VALID_BRANCH_AGENTS = ("eilat", "jerusalem", "beersheva")

# Display label for the frontend's "via <mode> (<model>)" meta line (see
# AgentChat.jsx) -- purely cosmetic, not read from n8n at runtime. All three
# branches currently share the same underlying model; update here if that
# changes per-branch.
BRANCH_AGENT_MODEL_LABEL = "google gemini 3.5 flash lite"


def model_label(agent):
    return f"{agent} Agent - {BRANCH_AGENT_MODEL_LABEL}"


def _extract_answer(data):
    """n8n's "Respond to Webhook" node commonly wraps a single result in a
    one-item list when items pass through the workflow unmodified -- unwrap
    that before reading the answer field. Accepts either {"output": ...}
    (the n8n AI Agent node's default output field name) or {"answer": ...},
    output checked first per the router workflow's documented contract.
    """
    if isinstance(data, list) and data:
        data = data[0]
    if isinstance(data, dict):
        return data.get("output") or data.get("answer")
    return None


def ask(agent, question, session_id=None, branch_id=None, selected_week=None):
    """Call the shared n8n branch-agent router webhook for `agent` (one of
    VALID_BRANCH_AGENTS). session_id/branch_id/branch_week are accepted for
    parity with the LangGraph agent's ask() signature but are not sent to
    n8n -- the router's only documented contract is {"question": "@<agent>
    <question>"}.

    Returns {"ok": True, "answer": <str>, "raw": <parsed JSON>} on success, or
    {"ok": False, "reason": ...} if the feature is disabled, unconfigured, or
    the webhook call fails. Never raises.
    """
    if not config.N8N_EILAT_AGENT_ENABLED:
        return {"ok": False, "reason": "The branch agent is not enabled."}
    if not config.N8N_EILAT_AGENT_WEBHOOK_URL:
        return {"ok": False, "reason": "The branch agent webhook is not configured."}

    verify_ssl = config.N8N_EILAT_AGENT_VERIFY_SSL
    n8n_question = f"@{agent} {question}".strip()

    logger.info(
        "branch agent request: agent=%s n8n_url=%s verify_ssl=%s",
        agent, config.N8N_EILAT_AGENT_WEBHOOK_URL, verify_ssl,
    )

    try:
        # TEMPORARY, local Docker development only (see config.py's
        # N8N_EILAT_AGENT_VERIFY_SSL comment): when verification is disabled
        # for this one call, also silence urllib3's InsecureRequestWarning
        # for the duration of that call only -- warnings.catch_warnings() is
        # a context-local override, so it never affects any other request
        # made anywhere else in the process.
        warning_scope = nullcontext()
        if not verify_ssl:
            warning_scope = warnings.catch_warnings()

        with warning_scope:
            if not verify_ssl:
                warnings.simplefilter("ignore", InsecureRequestWarning)
            response = requests.post(
                config.N8N_EILAT_AGENT_WEBHOOK_URL,
                json={"question": n8n_question},
                timeout=config.N8N_EILAT_AGENT_TIMEOUT_SECONDS,
                verify=verify_ssl,
            )

        logger.info("branch agent response: agent=%s status=%s", agent, response.status_code)

        if response.status_code != 200:
            return {"ok": False, "reason": f"Branch agent responded with HTTP {response.status_code}: {response.text[:300]}"}

        try:
            data = response.json()
        except ValueError:
            logger.warning("branch agent returned a non-JSON response: agent=%s body=%r", agent, response.text[:300])
            return {"ok": False, "reason": "Branch agent returned a non-JSON response."}

        answer = _extract_answer(data)
        if answer is None:
            logger.warning("branch agent response missing 'output'/'answer' field: agent=%s data=%r", agent, data)
            return {"ok": False, "reason": "Branch agent response did not include an 'output' or 'answer' field."}

        return {"ok": True, "answer": answer, "raw": data}
    except requests.exceptions.ConnectionError:
        return {"ok": False, "reason": "Could not connect to the branch agent webhook."}
    except requests.exceptions.Timeout:
        return {"ok": False, "reason": f"Branch agent did not respond within {config.N8N_EILAT_AGENT_TIMEOUT_SECONDS}s."}
    except Exception as exc:  # noqa: BLE001 -- this client's whole purpose is to never raise
        logger.exception("branch agent request failed unexpectedly: agent=%s", agent)
        return {"ok": False, "reason": str(exc)}
