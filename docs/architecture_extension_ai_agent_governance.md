# Sunday Architecture Extension — AI Agent Governance & Enterprise AI

**Status:** Architectural extension to the approved System Design Document (v1.0). Design only — no implementation performed. Continues section numbering from the base document's Section 17 (Development Principles); Section 17 itself gets an addendum rather than a renumber.

**Why this extension exists:** the base document's Section 15 (AI Assistant and User Experience) already states the target shape — a decision-support interface that calls deterministic backend tools and never invents schedules. What it doesn't yet specify is *how* that agent is built, traced, evaluated, guarded, and governed once it stops being a single prompt-and-response call. This section makes that explicit, as its own first-class architecture layer, following the same grounded, nothing-invented discipline as the rest of the design.

---

## 0. Grounding: what exists today

Before specifying the target architecture, here is what the AI Assistant actually is right now, since this extension changes *how it's built*, not *what it's for*:

| Component | What it does today | What this extension does to it |
|---|---|---|
| `ai_assistant_service.py` | One `ask()` call: builds a single text context block, sends it plus conversation history to the model, returns prose. No tool calling, no multi-step reasoning. | Becomes the model-invocation step inside a LangGraph agent, not replaced. |
| `ai_context_builder.py` | Reads repositories directly and formats everything into one large text block per request. | Its retrieval logic is decomposed into individual typed tools (Digital Twin lookup, Chemistry lookup, etc.) the agent calls one at a time, only when needed. |
| `ollama_client.py` | Sole LLM transport; already an isolated module boundary — nothing else in the codebase talks to Ollama directly. | This existing boundary *is* the seam Section 23 (Future Model Strategy) builds on — it already proves the pattern works, just not yet behind an agent graph. |
| Tracing | A single `latency_ms` value per call. Nothing else is recorded. | Replaced by full trace/span capture (Section 19). |
| Evaluation | None. | New first-class layer (Section 20). |
| Guardrails | The system prompt is the only defense against off-topic or adversarial input. | New explicit input/output/tool guardrail layers (Section 21). |

Nothing about the deterministic Planning Engine (Sections 10–11) changes because of this extension. The agent calls it as a tool; it does not reimplement or influence its scoring.

---

## 18. AI Agent Architecture

The AI Assistant evolves from a single-shot chatbot into a planning agent capable of multi-step reasoning over backend tools, orchestrated by **LangGraph**.

### 18.1 Capabilities

| Capability | Description | Backend dependency |
|---|---|---|
| Multi-step reasoning | The agent plans a sequence of tool calls instead of answering from one static context block. | LangGraph graph execution |
| Tool calling | Each backend capability (retrieval, simulation, generation) is exposed as one typed tool with a defined input/output schema. | Backend API layer |
| Backend API integration | All tools call existing Flask endpoints (or thin service-layer wrappers of them) — never repositories or DynamoDB directly from agent code. | `app.py` routes / services |
| Planning context management | The graph tracks which branch, week, and schedule the conversation is currently about, so follow-up questions ("now try Financial Balanced instead") don't require re-stating context. | New: agent session state |
| Conversation memory | Short-term (current session) and optionally long-term (per branch manager) memory, stored outside the LLM call itself. | New: memory store (Section 19 ties this to Langfuse session replay) |
| Digital Twin retrieval | Tool wrapping `DigitalTwinRepository`/`digital_twin_service` reads — read-only. | Existing repository, exposed via a new thin API if not already routed |
| Employee Chemistry retrieval | Tool wrapping `EmployeeChemistryRepository` reads — read-only. | Existing repository (Section 8 of the base document) |
| Schedule simulation | Tool wrapping `virtual_shift_simulation_service.py` — triggers, never replaces, the deterministic simulator. | Existing service |
| Recommendation explanation | The agent's final synthesis step: turns tool outputs (scores, flags, predictions) into prose. This is the *only* place the LLM's own words reach the user. | N/A — pure LLM step, grounded only in prior tool outputs |

### 18.2 Hard boundary

**The LLM must never access databases directly.** Every tool the agent can call is a backend API call (HTTP, or an in-process service function that itself only talks to repositories) — never a raw DynamoDB/S3 client handed to agent code. This is the same separation of concerns the base document already enforces between the React frontend and the backend (Section 14: "n8n performs orchestration only... Backend APIs own all business logic") — the agent is simply a second caller of that same boundary, not an exception to it.

### 18.3 Agent graph (conceptual)

```
User question
  → Router node            (classify: BI question / planning request / simulation request / out of scope)
  → Tool node(s)            (Digital Twin retrieval, Chemistry retrieval, Planning Engine call,
                              Simulation call — 0 to N calls, chosen by the graph, not fixed)
  → Guardrail node          (validate tool outputs before synthesis — Section 21)
  → Synthesis node          (LLM turns tool outputs into an explanation — never invents a number)
  → Response
```

Every node boundary is a Langfuse span (Section 19). The Planning Engine and Simulation nodes call the exact same deterministic services the manual UI flows already call (`weekly_scheduling_service.generate_schedules`, `virtual_shift_simulation_service`) — the agent is a second front door onto the same engine, not a parallel implementation of it.

---

## 19. Observability

Enterprise use requires that every AI decision be inspectable after the fact, not just monitorable in aggregate. **Langfuse** is the primary observability platform for the agent layer.

| Signal | What's captured | Why it matters |
|---|---|---|
| Prompt tracing | Every prompt sent to the model, with the exact variables that filled it | Reproduce and audit any specific answer |
| Tool call tracing | Every tool invocation: name, input, output, duration | Diagnose wrong recommendations back to the specific data the agent read |
| Agent execution tracing | The full LangGraph node path taken for a given request | Understand *why* the agent chose a given sequence of tools |
| Conversation history | Full multi-turn session, linked by session ID | Support session replay and long-term memory debugging |
| Latency monitoring | Per-node and end-to-end timing | Distinguish a slow tool call from a slow model call |
| Error monitoring | Tool failures, model timeouts, guardrail rejections | Operational alerting, distinct from business-logic errors |
| Cost monitoring | Token spend per request, per branch manager, per day | Budget control once usage moves beyond local Ollama |
| Token monitoring | Input/output token counts per call | Feeds both cost monitoring and prompt-size regression detection |
| Prompt versioning | Which system-prompt/template version produced a given trace | Ties an answer to a specific, auditable prompt revision |
| Session replay | Reconstruct a full conversation, including every tool call, from the trace store | Support and debugging without asking the manager to reproduce the issue |

**Principle:** every trace ID generated by the agent is propagated into backend logs for any tool call it triggers (e.g., a schedule generated via the agent carries the originating trace ID on its `WeeklyScheduleRecommendation` record, alongside `engine_version`). This lets a manager's question be traced end-to-end: prompt → tool calls → Planning Engine run → resulting schedule.

---

## 20. AI Evaluation

Evaluation is a first-class, continuously running component — not a one-off benchmark.

### 20.1 What is evaluated

| Category | Metric examples | Data source |
|---|---|---|
| Recommendation quality | Was the explanation grounded in the tool outputs it cited? | Langfuse trace + guardrail output-validation results |
| Planning quality | Did generated schedules satisfy hard constraints, avoid unfilled shifts where avoidable? | `risk_summary`, `unfilled_shifts` fields the Planning Engine already emits |
| Prediction accuracy | Sales prediction error, gross profit prediction error | `predicted_weekly_sales_ils` / `predicted_weekly_gross_profit_ils` vs. the following week's actual `completed_shifts.csv` + `sales.csv` import |
| Hallucination rate | Did the synthesis step state a number/name not present in any tool output? | Automated check: every numeric/named entity in the response must trace back to a tool output span |
| Tool selection quality | Did the agent call the right tool(s) for the question, and not call irrelevant ones? | Agent execution trace vs. labeled/expected tool sequence |
| Response quality | Clarity, relevance, actionability (human or LLM-judged) | Sampled trace review |

### 20.2 Offline and online evaluation

- **Offline evaluation** runs against a fixed set of recorded traces/scenarios (regression suite) — run on every prompt or agent-graph change, before deployment, the same way the backend's own pytest suite gates every service change today.
- **Online evaluation** runs continuously against live traffic — sampled trace scoring, drift detection on prediction error over time (this is the natural evaluation point for the sales/profit prediction error above, since ground truth only exists after a week completes).

### 20.3 Pluggable evaluation layer

The evaluation layer sits behind one internal interface (conceptually: `evaluate(trace) -> ScoreSet`) so the underlying framework is swappable without touching the agent or the Planning Engine:

```
Agent / Planning Engine  →  Langfuse trace store  →  Evaluation adapter  →  {OpenEvals | Ragas | DeepEval | custom}
```

**Implementation note (flagged, not yet designed in detail):** prediction-accuracy evaluation needs a durable predicted-vs-actual record — today's `WeeklyScheduleRecommendation` stores the prediction, and completed-week imports (Section 5.3 / Section 9.2) store the actual outcome, but nothing currently joins the two for evaluation purposes. This extension does not mandate a new DynamoDB entity for this outright (per the base document's "no new architecture decisions without asking" discipline) — it flags that offline sales/profit-error evaluation needs *some* join between a published schedule and its realized completed-week data, and that decision should be made explicitly when Evaluation moves from design to implementation.

---

## 21. AI Guardrails

The AI Assistant is protected by three independent guardrail layers — input, output, and tool — each of which can reject or modify a request/response without the other two.

### 21.1 Input guardrails

| Check | Purpose |
|---|---|
| Prompt injection detection | Reject attempts to override the system prompt via user input |
| Jailbreak detection | Reject attempts to extract system prompt contents or bypass grounding rules |
| Malicious instruction detection | Reject requests asking the agent to perform out-of-scope or unsafe actions |
| Irrelevant conversation filtering | Redirect questions unrelated to workforce planning back on-topic |
| Unsupported request detection | Reject requests referencing entities/capabilities the platform doesn't have (e.g., a branch that doesn't exist), before they reach a tool call |

### 21.2 Output guardrails

| Check | Purpose |
|---|---|
| Response validation | Confirm the response only references entities returned by tool calls in this trace |
| Hallucination detection | Flag any number, name, or score not traceable to a tool output span |
| Business rule validation | Confirm the response doesn't contradict a hard constraint (e.g., claiming a schedule is valid when `minimum_threshold_check.meets_minimum_thresholds` is `false`) |
| Sensitive information filtering | Prevent leaking one branch's data into another manager's session, or exposing internal fields not meant for the assistant's audience |
| Confidence thresholds | Suppress or caveat responses built on low-confidence Digital Twin data (reusing the existing `profile_confidence` field already on every Twin) |

### 21.3 Tool guardrails

**The LLM must never execute a tool directly against backend state.** Every tool call is a request the agent *proposes*; the backend is the sole authority that actually executes it, and it validates, independently of what the agent asked for:

- **Permissions** — does this session's branch manager have any access at all to act
- **Branch ownership** — does the requested branch belong to this manager
- **Employee visibility** — is the requested employee data visible to this caller
- **Operation safety** — is this a read (always allowed if visible) or a write/generate action (subject to the same validation the existing UI-driven endpoints already apply, e.g. `_validate_generate_request`)

This mirrors exactly how the base document already requires n8n to never embed business logic (Section 14) — the agent, like n8n, is an orchestrator in front of the backend, never a second implementation of its authorization.

### 21.4 Guardrail flow

```
Agent-proposed tool call
  → Tool guardrail (permission / ownership / visibility / safety check)
      → REJECTED → structured refusal returned to agent, logged as a guardrail event (Langfuse)
      → ALLOWED  → backend executes, returns real result
  → Output guardrail (validate synthesis against tool outputs)
      → REJECTED → response withheld / caveated
      → ALLOWED  → response returned to user
```

---

## 22. AI Governance

| Dimension | What's versioned/tracked | Existing hook in this codebase |
|---|---|---|
| Model versioning | Which underlying model (and provider) produced a response | `ollama_client.py`'s existing `model`/`mode` fields, extended to any future provider |
| Prompt versioning | Which system-prompt/tool-schema revision was active | New: prompt registry, referenced by version in every trace |
| Configuration versioning | Agent-graph structure, guardrail thresholds, evaluation weights | Same versioned-JSON convention already used for `scheduling_constraints.json` / `objective_weights.json` |
| Auditability | Full record of what was asked, what was retrieved, what was answered | Langfuse trace store (Section 19) |
| Reproducibility | Given a trace ID, re-run the same tool calls against the same (or a snapshotted) data state and get a consistent answer | Requires the tool layer to be deterministic given its inputs — already true of the Planning Engine (`ENGINE_VERSION`) and Digital Twin (`twin_version`) |
| Traceability | Every recommendation links back to {model version, prompt version, planning engine version, Twin/Chemistry snapshot} | New: one governance record per agent-triggered recommendation, keyed by trace ID |

**Principle:** every AI-produced recommendation must be explainable and reproducible after the fact — not just at the moment it was generated. This extends the base document's existing versioning discipline (`engine_version: "2.0"` on every schedule, `twin_version` on every Digital Twin) to the agent layer itself, rather than introducing a separate, disconnected notion of "AI version."

---

## 23. Future Model Strategy

The architecture remains **model-agnostic** by design. The AI Assistant must be able to move between Amazon Bedrock, Claude, GPT, Gemini, and open-source models without any change to the Planning Engine, and with only a swap at one seam in the agent layer.

| Provider | Typical use case | Switch cost |
|---|---|---|
| Local/self-hosted open-source (current: Ollama) | Default, zero external dependency, current dev/demo mode | Baseline — already isolated behind `ollama_client.py` |
| Amazon Bedrock | Managed hosting, AWS-native integration (the project already has real Bedrock resources provisioned per the base assessment) | One provider-adapter implementation |
| Claude / GPT / Gemini | Higher-capability reasoning for complex multi-step planning conversations | One provider-adapter implementation each |

This is a direct extension of a pattern that already exists in the codebase: `ollama_client.py` is the *only* module that talks to a model provider, and everything above it (the assistant service, and now the agent graph) is provider-blind. This extension generalizes that single-provider boundary into a proper provider interface so a second implementation can be added without touching the agent graph, the tools, or the Planning Engine.

**Principle:** the Planning Engine (Sections 10–11) has no dependency on, or awareness of, which LLM is driving the agent above it. It only ever receives fully-formed, validated tool calls.

---

## 24. AI Security

| Layer | Control |
|---|---|
| Authentication | Every agent session is tied to an authenticated branch manager identity (ties into the base document's noted current gap: real auth is still owed per the platform-hardening roadmap) |
| Authorization | Tool guardrails (Section 21.3) enforce branch ownership and employee visibility on every call, independent of what the agent requests |
| API security | All tool calls traverse the same backend API surface as the frontend — no separate, less-guarded path for agent traffic |
| Rate limiting | Per-session and per-branch-manager limits on agent requests and underlying tool/model calls |
| Prompt injection protection | Input guardrails (Section 21.1); treated as a security control, not just a quality control |
| Secrets management | Model provider credentials (API keys, Bedrock ARNs) never enter the prompt/tool-call payload or any trace; held only in backend configuration |
| Least privilege | The agent's tool set only exposes read operations and the existing, already-validated generate/simulate operations — it has no direct write/delete capability that doesn't already exist as a guarded backend endpoint |
| Audit logs | Every tool call, guardrail decision, and final response is logged via Langfuse (Section 19), independent of application-level logs |

---

## Section 17 — Addendum: Development Principles

The following principles extend the base document's Section 17 and apply specifically to the AI agent layer described above:

- **AI Observability by Design** — every agent decision must be traceable after execution, not just monitorable in aggregate (Section 19).
- **Evaluation by Design** — recommendation, planning, and prediction quality are continuously measured, not benchmarked once (Section 20).
- **Explainability by Design** — every recommendation must trace back to the specific tool outputs and data snapshot that produced it (Section 22).
- **Security by Design** — guardrails and authorization are enforced at the tool boundary, not left to the model's judgment (Sections 21, 24).
- **Model-Agnostic Design** — no component outside the single provider-adapter seam may depend on a specific LLM provider (Section 23).
- **Human-in-the-loop Decision Making** — the branch manager always makes the final scheduling decision; the AI only recommends and explains, exactly as already established for the Planning Engine's role in Section 15.

---

## 25. Diagrams

### 25.1 Primary architecture flow

```
User
  ↓
Frontend
  ↓
LangGraph Agent
  ↓
Langfuse            (every node transition traced)
  ↓
Backend APIs
  ↓
Planning Engine
  ↓
Digital Twins
  ↓
Employee Chemistry
  ↓
S3
  ↓
DynamoDB
```

### 25.2 Evaluation flow

```
Live agent traffic ──────────────┐
                                  ↓
Recorded traces (Langfuse) ── Evaluation adapter ── {OpenEvals | Ragas | DeepEval}
                                  ↓                          ↓
                          Offline regression suite   Online continuous scoring
                          (runs pre-deployment)       (runs against live traffic,
                                                        drift/prediction-error tracking)
```

### 25.3 Guardrail flow

```
User input
  → Input guardrails (injection / jailbreak / malicious / off-topic / unsupported)
      → REJECTED → refusal, logged
      → ALLOWED  → Agent proposes tool call(s)
                     → Tool guardrails (permission / branch ownership / visibility / safety)
                         → REJECTED → refusal, logged
                         → ALLOWED  → Backend executes, returns real data
                     → Output guardrails (validation / hallucination / business-rule / confidence)
                         → REJECTED → response withheld or caveated
                         → ALLOWED  → Response returned to user
```
