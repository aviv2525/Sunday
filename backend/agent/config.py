"""Agent-wide configuration, read from environment variables at call time --
same convention as ollama_client.py (no hidden global state, safe defaults
so nothing crashes when a var is absent in local dev/tests).
"""
import os

# -- Model provider ----------------------------------------------------------
# The agent reuses the existing, unmodified services/ollama_client.py rather
# than talking to Ollama directly -- see agent/providers/ollama_provider.py.
AGENT_MODEL_PROVIDER = os.getenv("AGENT_MODEL_PROVIDER", "ollama")

# -- Langfuse -----------------------------------------------------------------
LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY", "")
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY", "")
# LANGFUSE_BASE_URL is the current Langfuse-documented name (region-specific,
# e.g. https://us.cloud.langfuse.com); LANGFUSE_HOST is the older SDK-era
# name. Prefer BASE_URL so a region-specific project (US/EU cloud or
# self-hosted) is never silently pointed at the wrong host.
LANGFUSE_HOST = os.getenv("LANGFUSE_BASE_URL") or os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com")
LANGFUSE_ENABLED = bool(LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY)
# Keeps this dev/test box's traces filterable away from any future
# real-deployment traces in the same Langfuse project (see best-practices
# guidance on the environment attribute) -- defaults to "development" since
# no production Langfuse deployment exists yet.
LANGFUSE_ENVIRONMENT = os.getenv("LANGFUSE_ENVIRONMENT", "development")

# -- Session memory -----------------------------------------------------------
# How long an AgentSessions record lives before DynamoDB TTL reclaims it.
AGENT_SESSION_TTL_SECONDS = int(os.getenv("AGENT_SESSION_TTL_SECONDS", str(60 * 60 * 24 * 3)))  # 3 days
AGENT_SESSION_MAX_TOOL_CONTEXT = int(os.getenv("AGENT_SESSION_MAX_TOOL_CONTEXT", "8"))

# -- Guardrails ---------------------------------------------------------------
AGENT_TOOL_TIMEOUT_SECONDS = int(os.getenv("AGENT_TOOL_TIMEOUT_SECONDS", "20"))

# -- Branch specialist agents (n8n) --------------------------------------------
# Explicit, non-routed call-out to n8n's shared "agent-router" workflow --
# triggered only by the assistant selector in the frontend (see AgentChat.jsx
# / services/n8n_eilat_agent_client.py). No automatic routing/intent
# classification exists here; this is intentionally separate from the
# LangGraph agent above and never affects its behavior. One webhook serves
# all branches (eilat/jerusalem/beersheva) -- which specialist answers is
# decided by n8n from an "@<agent>" prefix the client adds to the question.
# Vars keep their original N8N_EILAT_AGENT_* names for backward compatibility
# with existing .env files, even though they now configure the shared,
# multi-branch router, not an Eilat-only endpoint. Disabled by default so an
# unset webhook URL is a safe, inert default rather than a silent failure.
N8N_EILAT_AGENT_WEBHOOK_URL = os.getenv("N8N_EILAT_AGENT_WEBHOOK_URL", "")
N8N_EILAT_AGENT_ENABLED = os.getenv("N8N_EILAT_AGENT_ENABLED", "false").strip().lower() == "true"
N8N_EILAT_AGENT_TIMEOUT_SECONDS = int(os.getenv("N8N_EILAT_AGENT_TIMEOUT_SECONDS", "30"))
# TEMPORARY, local Docker development only: some local/corporate networks
# (TLS-inspecting proxies, etc.) present a self-signed certificate for the
# n8n cloud host, which fails standard certificate verification. This flag
# lets that one specific webhook call skip verification without touching
# SSL behavior anywhere else in the app. Defaults to True (verification on)
# -- must only be set to false for local development, never in production.
N8N_EILAT_AGENT_VERIFY_SSL = os.getenv("N8N_EILAT_AGENT_VERIFY_SSL", "true").strip().lower() != "false"

# -- MVP authorization stand-in ------------------------------------------------
# No real auth/identity exists anywhere in this backend yet (verified across
# app.py -- zero matches for password/auth/token/session). Flagged as a
# blocking decision in docs/ai_agent_implementation_plan.md. Until real
# identity exists, every agent session is attributed to this single
# hardcoded operator so authorization guardrails have *something* concrete
# to check rather than silently no-op-ing.
DEFAULT_OPERATOR_USER_ID = os.getenv("AGENT_DEFAULT_USER_ID", "operator-mvp")

PROMPT_VERSION = "v1"
