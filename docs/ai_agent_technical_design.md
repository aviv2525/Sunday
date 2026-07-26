# Sunday AI Agent — Technical Design

**Status:** Design only — no implementation or code changes. The main System Design Document and its AI Agent Governance & Enterprise AI extension (`docs/architecture_extension_ai_agent_governance.md`) are stable and unmodified. This document is the concrete technical design that sits underneath that extension's Sections 18–25: where that document set the architectural principles (LangGraph, Langfuse, guardrails, governance, model-agnosticism), this document specifies the graph, the tools, the prompts, and the deployment shape needed to actually build it.

**Grounding convention:** every claim below about "this already exists" is checked against the current codebase, not assumed. Where a capability described here has no backend endpoint or field to back it yet, that gap is stated explicitly rather than written as if it already existed.

---

## 1. AI Agent Vision

The Sunday AI Assistant is an **intelligent workforce planning agent**, not a chatbot. A chatbot answers questions from a single context dump; an agent decides *which* backend capability answers the question, retrieves only what's needed, and can chain multiple capabilities together before responding.

Its responsibilities:

- Understanding business questions (classifying intent: information lookup vs. planning action vs. comparison vs. simulation)
- Retrieving business context (Digital Twins, Employee Chemistry, branches, schedules — always through backend tools, never invented)
- Selecting backend tools (deciding which of the catalog in Section 3 answers the question, and in what order)
- Explaining planning decisions (turning `dimension_scores`, `risk_summary`, and similar structured output into prose a branch manager can act on)
- Comparing employees (Digital Twin trait comparison)
- Comparing schedule alternatives (Optimal Balanced vs. Financial Balanced — reusing the objective-function output that already exists)
- Running business simulations (triggering the existing Virtual Shift Simulation engine, not reimplementing it)
- Helping managers make better scheduling decisions — always as a second opinion, never as the decision-maker

**Hard rule, unchanged from the Governance extension:** the AI never performs business logic itself. Scoring, ranking, constraint enforcement, and prediction all remain inside the deterministic Planning Engine and its supporting services. The agent's only job is orchestration (deciding what to call) and explanation (describing what came back). If a future capability would require the LLM to compute a score or make a scheduling decision, that is out of scope for this design and would need its own explicit approval, per the Governance extension's Human-in-the-loop principle.

| | Today (`ai_assistant_service.py`) | Target (this design) |
|---|---|---|
| Shape | One `ask()` call: build one text context block, send to model, return prose | A LangGraph agent that plans, calls tools selectively, and synthesizes |
| Context | Everything the question *might* need, dumped in one prompt (`ai_context_builder.py`) | Only what the plan actually needs, retrieved tool-by-tool |
| Multi-step questions | Not supported — one call, one answer | Supported — tool execution node can loop across a plan |
| Traceability | One `latency_ms` field | Full trace/span tree (Section 6) |

---

## 2. LangGraph Architecture

### 2.1 Graph nodes

| Node | Responsibility | LLM call? |
|---|---|---|
| **Entry point** | Receives `{question, conversation_history, session_id, branch_context?}`; initializes/loads `AgentState`; runs input guardrails (Section 9) before anything else executes | No |
| **Planner node** | Classifies intent and produces a structured plan: which capabilities (not literal tool names yet) are needed to answer the question, and in what order | Yes — small, structured-output call |
| **Routing node** | Deterministically maps the planner's plan onto concrete tool calls from the catalog (Section 3), resolving branch/week/employee identifiers already held in state | No — this is intentionally not an LLM step (see 2.4) |
| **Tool execution node** | Executes each mapped tool call against backend APIs, applies business guardrails per call (Section 9), writes results into shared state; may hand control back to the routing node if the plan has remaining steps | No |
| **Response synthesis node** | Given only what is now in state (tool outputs), produces the explanation the manager reads | Yes |
| **Evaluation node** | Runs an inline groundedness/consistency check against the synthesis output before it's released (lightweight, online check — not the full offline evaluation suite); logs a score to the trace either way | No (rule-based check) or a small LLM-as-judge call, configurable |
| **Final response node** | Assembles `{answer, tool_calls_made, confidence, trace_id}` and returns it to the caller | No |

### 2.2 Graph flow

```
Entry point
  → Input guardrails                    (Section 9 — reject/allow)
  → Planner node                        (LLM: what does this question need?)
  → Routing node                        (deterministic: plan → tool calls)
  → Tool execution node ──┐
       │                  │  (loop back to Routing if the plan has more steps,
       │                  │   e.g. "retrieve both employees' twins, then compare")
       └──────────────────┘
  → Response synthesis node             (LLM: state → explanation)
  → Evaluation node                     (groundedness / consistency check)
      → fails hard check → back to Response synthesis (one retry, then a
                             flagged/caveated response — never a silent failure)
      → passes           → Final response node
  → Response
```

### 2.3 Shared state

LangGraph threads one state object through every node. Grouped by the categories the design brief specifies:

| Group | Fields | Populated by | Lifetime |
|---|---|---|---|
| **Conversation state** | `session_id`, `trace_id`, `current_question`, `conversation_history` (last N turns, mirroring today's `MAX_HISTORY_MESSAGES` convention), `branch_manager_id` | Entry point (id/history), every node (trace_id) | Session |
| **Planning state** | `intent`, `plan` (ordered capability list from Planner), `tool_call_log` (what was actually called, with args/results), `retry_count` | Planner, Routing, Tool execution | Single turn |
| **Branch context** | `branch_id`, `branch_city` | Entry point (from request) or carried over from a prior turn in the same session | Session (until explicitly changed) |
| **Selected week** | `week_start`, `week_end` | Entry point or carried over, same rule as branch context | Session (until explicitly changed) |
| **Retrieved Digital Twins** | `{employee_id: twin_snapshot}` | Tool execution (`GetEmployee`/`CompareEmployees`) | Single turn (never cached across turns — see Section 5) |
| **Retrieved Chemistry** | `{pair_key: chemistry_record}` | Tool execution | Single turn |
| **Retrieved schedules** | `{schedule_id: schedule_snapshot}` (full `GenerateSchedule`/`ExplainSchedule` output) | Tool execution | Single turn, though the *identifiers* (`schedule_id`s just generated) may be carried into the next turn via planning state so a follow-up like "now simulate the second one" doesn't need re-generation |

### 2.4 Why routing is deterministic, not a second LLM call

The Planner decides *what the user wants*; the Router decides *which exact tool calls satisfy that*, using the same kind of explicit mapping the base system already uses everywhere else (e.g., `_validate_generate_request`'s explicit field checks, not an LLM guessing at valid requests). Keeping tool dispatch deterministic:

- Keeps the "AI never performs business logic" boundary sharp — even *tool selection logic* for well-understood intents stays out of the LLM's hands where it can be.
- Makes the graph's behavior testable the same way the rest of this codebase is tested (given a plan, assert the exact tool calls produced) — no LLM non-determinism in the dispatch path itself.
- Matters even more for providers without reliable structured tool-calling (see Section 10).

---

## 3. Tool Catalog

Every tool calls a backend API — either over HTTP or, for the MVP in-process deployment (Section 11), the same service-layer function the Flask route itself calls. **No tool ever imports a repository or touches DynamoDB/S3 directly.** Where a tool's backing endpoint does not exist yet, that gap is stated, not silently assumed away.

### 3.1 Employee Tools

| Tool | Backend call | Input | Output | Notes |
|---|---|---|---|---|
| `GetEmployee` | `GET /employees/<id>` + `GET /employees/<id>/twin` | `employee_id` | Employee record + Digital Twin snapshot (`overall_twin_score`, 8 category scores, `profile_confidence`, `twin_version`) | Both existing endpoints |
| `CompareEmployees` | Composed from `GetEmployee` × N | `employee_ids: [int, ...]` | List of twin snapshots, aligned for side-by-side comparison | No dedicated backend endpoint exists; this is an agent-side composition over `GetEmployee` for v1. If comparison becomes a frequent, expensive operation, promoting it to one backend endpoint is a future optimization, not a v1 requirement |
| `ExplainEmployee` | Uses `GetEmployee`'s already-retrieved data | `employee_id` | Prose explanation of the twin's scores | Pure synthesis tool — no additional backend call |

### 3.2 Planning Tools

| Tool | Backend call | Input | Output | Notes |
|---|---|---|---|---|
| `GenerateSchedule` | `POST /weekly-schedules/generate` | `branch_id`, `submission_batch_id`, `staffing_requirements?` | Exactly 2 schedules (`Optimal Balanced`, `Financial Balanced`), each with `dimension_scores`, `predicted_weekly_gross_profit_ils`, `predicted_weekly_sales_ils`, `minimum_threshold_check`, `risk_summary`, `unfilled_shifts`, `engine_version` | Existing endpoint, unchanged |
| `CompareAlternatives` | Composed from two already-retrieved `GenerateSchedule` results | `schedule_id_a`, `schedule_id_b` | Side-by-side `dimension_scores`/prediction diff | Pure composition over state already held — no new backend call needed if both schedules came from the same `GenerateSchedule` call this turn |
| `ExplainSchedule` | `GET /weekly-schedules/<schedule_id>` | `schedule_id` | Full schedule detail for synthesis | Existing endpoint |
| `RunSimulation` | `POST /virtual-shift-simulation/run-from-schedule/<schedule_id>` | `schedule_id` | `team_score`, `overall_simulation_score`, burnout/coverage detail | Existing endpoint |

### 3.3 Analytics Tools

| Tool | Backend call | Input | Output | Notes |
|---|---|---|---|---|
| `PredictSales` | *Gap — see below* | `branch_id`, `week_start` | `predicted_weekly_sales_ils` | No standalone prediction endpoint exists today; this figure currently only exists as a field on a `GenerateSchedule` (or `RunSimulation`) response |
| `PredictGrossProfit` | *Gap — see below* | `branch_id`, `week_start` | `predicted_weekly_gross_profit_ils` | Same gap as above |
| `ExplainPrediction` | Uses whichever of the above is chosen | `branch_id`, `week_start` | Prose explanation | Pure synthesis tool |

**Flagged implementation decision:** a "just predict, don't generate" question has two options, and this design does not silently pick one: (a) reuse `GenerateSchedule` and read `predicted_weekly_*_ils` off its result — simplest, but it also creates/persists a `WeeklyScheduleRecommendation` as a side effect of what the manager only meant as a question; or (b) add a small new read-only endpoint that returns the same figures without persisting a recommendation. This should be decided explicitly when this section moves to implementation — it is not a large decision, but it is a real one, consistent with this project's "no new architecture decisions without asking" discipline.

### 3.4 Business Tools

| Tool | Backend call | Input | Output | Notes |
|---|---|---|---|---|
| `BranchSummary` | `GET /platform/overview` | `branch_id?` | Platform/branch KPIs | Existing endpoint; branch-scoping the response may need a query param added if it doesn't already support one |
| `WorkforceHealth` | `GET /dashboard/workforce-intelligence` | `branch_id?` | Workforce intelligence summary | Existing endpoint |
| `StaffingWarnings` | *Gap — see below* | `branch_id`, `week_start` | Understaffed/unfilled-shift warnings | No standalone endpoint; today this is the `risk_summary`/`unfilled_shifts` block already present on a `GenerateSchedule` result for that branch/week. Flagged the same way as the Analytics gap above — a dedicated read-only endpoint may be worth adding once this tool is used often enough to justify it |

---

## 4. Prompt Strategy

Four distinct prompt families, each with a narrow job — this replaces today's single `SYSTEM_PROMPT` (which currently does everything: identity, grounding rule, and context all at once).

| Prompt family | Used by | Job | Key constraint |
|---|---|---|---|
| **System prompts** | Every LLM node | Establish agent identity and the non-negotiable rules (never invent a fact, never perform scheduling logic, defer all business decisions to tool output) | Small, stable, rarely changes |
| **Planner prompts** | Planner node | Classify intent, produce a structured plan (not free text) | Structured output required — the plan is consumed programmatically by the Router, not read by a human |
| **Explanation prompts** | Response synthesis node | Turn tool outputs into grounded prose, explicitly instructed to cite only fields present in state | Must degrade gracefully to "I don't have that information" rather than fill gaps |
| **Simulation prompts** | Response synthesis node, when state includes `RunSimulation` output | Translate burnout/coverage/team-score figures into manager-facing risk language | Must not soften or hide a genuine risk flag |

**Versioning:** every prompt template is stored with an explicit version identifier, and that version is recorded on every trace (Section 6) and referenced in the Governance extension's traceability requirement (`docs/architecture_extension_ai_agent_governance.md`, Section 22). The simplest implementation, consistent with this project's existing versioned-JSON convention (`scheduling_constraints.json`, `objective_weights.json`), is a small `prompts/` directory of versioned template files rather than a database-backed prompt store — sufficient for the current scale, upgradeable later without changing how the rest of the graph calls prompts.

---

## 5. Memory Strategy

| Memory type | Scope | Backing | Notes |
|---|---|---|---|
| Short-term conversation memory | Current session | In `AgentState.conversation_history`, capped at the last N turns (mirrors today's `MAX_HISTORY_MESSAGES = 12`) | Not persisted beyond the session unless the manager's client resends it |
| Planning session memory | Current session | `AgentState` planning fields (which branch/week/schedule alternatives are "in view") | Lets follow-ups like "now try Financial Balanced instead" work without re-stating context |
| Branch context | Current session, carried across turns | `AgentState.branch_id`/`branch_city` | Explicitly a *session-scoped* value — never promoted to a persistent per-manager preference without a separate decision |
| Week context | Current session, carried across turns | `AgentState.week_start`/`week_end` | Same rule as branch context |

### 5.1 Why long-term business memory belongs in Digital Twins, not the LLM

The agent must **not** accumulate its own persistent belief about an employee across sessions. If the agent "remembers" that an employee is a strong performer from a conversation last week, and that belief isn't re-derived from the Digital Twin each time, two divergent sources of truth about that employee now exist — one inside the deterministic, versioned, confidence-weighted Twin (`twin_version`, `profile_confidence`, incremental operational blending), and one inside whatever memory store the agent maintains, with none of those guarantees.

Digital Twins already are the system's long-term memory: they are incrementally updated from real operational evidence, carry an explicit confidence score that grows only as real shifts accumulate, and are versioned. The agent's job is to **query** that memory fresh each time, not to maintain a second, ungoverned copy of it. This is the same principle as Section 18.2 of the Governance extension ("the LLM must never access databases directly") applied one level up: the LLM must also never become a database.

---

## 6. Langfuse Integration

Langfuse is mandatory (per the Governance extension, Section 19) and is designed here at the trace/span level.

### 6.1 Trace structure

- **One trace per user turn** (one question in, one response out), tagged with `session_id` so a full conversation can be reconstructed for replay.
- **One span per graph node** the turn actually executes (Planner, Routing, each individual tool call inside Tool execution, Response synthesis, Evaluation).
- **Tool call spans** additionally record: tool name, input arguments, output summary, and the backend endpoint/service function invoked.

### 6.2 Per-span attributes

| Attribute | Captured on |
|---|---|
| Latency (ms) | Every span |
| Input/output token counts | LLM spans (Planner, Synthesis, Evaluation-if-LLM-based) |
| Cost estimate | LLM spans, using the active model/provider's rate |
| Prompt version | Every LLM span (Section 4) |
| Model + provider | Every LLM span |
| Tool name, args, result | Tool execution spans |
| Guardrail decision (pass/reject + reason) | Input/business/output guardrail checkpoints (Section 9) |

### 6.3 Sessions and replay

Every trace in a `session_id` is queryable as one ordered sequence, so a support engineer (or the branch manager, through a future UI) can replay exactly what was asked, what was retrieved, and what was said — not just the final answer.

### 6.4 Dashboards the development team should monitor

1. **Latency** — p50/p95 broken out by node type, to distinguish a slow tool call (backend/DB issue) from a slow model call (provider issue).
2. **Error rate** — tool failures, guardrail rejections, model timeouts, tracked separately from each other.
3. **Cost** — token spend per day and per branch manager, once usage extends beyond local Ollama.
4. **Tool usage** — call frequency per tool from the catalog in Section 3; surfaces both dead tools and hot paths worth optimizing (e.g., promoting `CompareEmployees` to a real endpoint if it's called constantly).
5. **Evaluation score trend** — hallucination rate and groundedness score over time (Section 7), to catch regressions from a prompt or model change before they compound.
6. **Prediction accuracy** — predicted vs. actual sales/gross profit, once a completed week's data lands (Section 7.3).
7. **Session volume / active managers** — basic usage tracking.

---

## 7. Evaluation Framework

### 7.1 What is measured

| Metric | Definition | Data source |
|---|---|---|
| Recommendation quality | Did the agent's tool selection and final answer actually address the question asked? | Trace review, labeled scenarios |
| Explanation quality | Is the synthesis clear, specific, and actionable — not generic? | Human or LLM-judge scoring on sampled traces |
| Tool selection | Did the Router choose the correct tool(s) for the Planner's classified intent, with no unnecessary calls? | Compare `tool_call_log` against expected sequence for known scenarios |
| Prediction accuracy | Error between predicted and actual weekly sales/gross profit | Section 7.3 workflow |
| Hallucination rate | Did the synthesis state any number, name, or score not present in retrieved tool output? | Automated groundedness check (also runs inline in the Evaluation node, Section 2.1) |
| Response consistency | Does the same question against the same state produce a materially consistent answer across repeated runs? | Repeated-run comparison in the offline suite |

### 7.2 Offline and online evaluation

- **Offline evaluation** runs a fixed, versioned set of scenarios (recorded real traces plus hand-authored edge cases) on every prompt, graph, or tool-catalog change, before deployment — the same gating discipline this project's pytest suite already applies to backend service changes.
- **Online evaluation** runs continuously against a sample of live traffic: groundedness/hallucination checks on every turn (cheap, rule-based, already happening in the Evaluation node), plus periodic LLM-judge scoring on a sampled subset (more expensive, run out-of-band, not blocking the response).

### 7.3 Predicted-vs-actual evaluation workflow (completed weeks)

This resolves the open question the Governance extension flagged (Section 20.3 there: "prediction-accuracy evaluation needs a durable predicted-vs-actual record... that decision should be made explicitly"). Design:

1. Every `GenerateSchedule` call — whether triggered through the agent or the existing UI flow — already produces a `WeeklyScheduleRecommendation` record carrying `predicted_weekly_sales_ils`, `predicted_weekly_gross_profit_ils`, `branch_id`, and `week_start`. Nothing new is needed here; this already exists.
2. When that same branch+week's completed data is later imported (`POST /weekly-performance/import`), the actual realized sales/profit for the week become computable from the imported `valid_records` (already validated and normalized by that step).
3. A new, small join step — run as part of the weekly import path, or as a lightweight scheduled job — matches the *selected/published* schedule for that `branch_id` + `week_start` to the newly-available actuals, and computes `sales_error = actual_sales - predicted_sales` (and the gross-profit equivalent).
4. The result is logged as an evaluation data point: if the original schedule was agent-generated, it's attached to the originating Langfuse trace as a score; if it came from the manual UI flow, it's still logged (evaluation applies to the Planning Engine's predictions generally, not only to agent-triggered ones).
5. **No new DynamoDB entity is required for v1** — the join reads two things that already exist (`WeeklyScheduleRecommendation`, completed-week import data) and writes its result as a Langfuse score/annotation rather than a new persisted table. If prediction-accuracy data ever needs to be queried independently of Langfuse (e.g., for a dashboard inside the app itself rather than in Langfuse), that would be a deliberate follow-up decision, not an assumption baked into this design.

### 7.4 Pluggable evaluation layer

Unchanged from the Governance extension: one internal adapter interface (`evaluate(trace) -> ScoreSet`) sits between the trace store and whichever framework runs the actual scoring, so DeepEval, Ragas, OpenEvals, or a custom scorer can be substituted without touching the agent graph or the Planning Engine.

```
Langfuse trace store → Evaluation adapter → { DeepEval | Ragas | OpenEvals | custom }
```

---

## 8. Human Feedback

| Action | How it's captured | Existing hook, or gap |
|---|---|---|
| **Accept** | Manager selects a schedule | Already exists: `POST /weekly-schedules/<schedule_id>/select`. Tag the corresponding Langfuse trace (if agent-generated) with a positive signal |
| **Reject** | Manager does not select an alternative | No explicit "reject" action exists today — the signal is currently only implicit (one alternative selected, the other left `candidate`). An explicit reject/dismiss action is a small, real gap worth adding rather than relying purely on the implicit signal |
| **Modify** | Manager wants different output than what was generated | No "edit a generated schedule" capability exists today — the only lever is regenerating with different `staffing_requirements`. For v1, "modify" is captured as *a regeneration request tied to the same conversation/trace*, logged as a correction signal, not a true in-place edit |
| **Rate explanation** | Manager scores the agent's prose (thumbs up/down, optional comment) | New — a small UI control plus one lightweight endpoint or direct Langfuse score attached to the response's `trace_id` |

**Storage:** feedback is logged as Langfuse scores/annotations on the originating trace — no new DynamoDB table needed for v1, consistent with the same reasoning as Section 7.3. If feedback needs to influence anything business-facing later (e.g., feeding back into Digital Twin scoring), that is explicitly a separate, future architectural decision — this design only captures and stores the signal.

**Future use in evaluation:** accepted recommendations with high explanation ratings become positive examples for the offline regression suite (Section 7.2); rejected or heavily modified recommendations become negative examples, surfacing exactly the kind of tool-selection or explanation-quality regressions Section 7.1 measures. This also gives the Planner/Router a labeled dataset if their routing logic is ever tuned — the deterministic Planning Engine itself never learns from feedback; only the orchestration layer around it might.

---

## 9. Guardrails

This section makes the Governance extension's Section 21 concrete against this specific graph's nodes.

| Layer | Checks | Enforced at | Failure behavior |
|---|---|---|---|
| **Input guardrails** | Prompt injection detection, jailbreak detection, unsupported-request detection (referencing an entity that doesn't exist, before it reaches a tool call) | Immediately after Entry point, before the Planner node runs | Reject with a structured refusal; log as a guardrail event; Planner never runs |
| **Business guardrails** | Branch authorization, employee visibility, planning permissions | Inside the Tool execution node, per individual tool call — independent of what the Planner/Router requested | Reject that specific tool call; the agent receives a structured denial (not a raw exception) and can inform the manager, but cannot retry around it |
| **Output guardrails** | Hallucination detection, confidence validation (low `profile_confidence` Twin data triggers a caveat), business rule validation (e.g., a response must not claim a schedule is valid if `minimum_threshold_check.meets_minimum_thresholds` is `false`), safe-response filtering | Inside/after the Evaluation node, before Final response | Withhold or caveat the response; one retry through Response synthesis is allowed before returning a flagged answer — never a silent pass-through of an ungrounded claim |

---

## 10. Model Strategy

The graph's two LLM-calling nodes (Planner, Response synthesis) are built against one internal model-invocation interface — the direct generalization of the isolation `ollama_client.py` already provides today (it is the *only* module that talks to a model provider). LangGraph is configured with a swappable chat-model binding rather than a hardcoded Ollama call.

| Provider | Tool-calling support | Notes |
|---|---|---|
| Local/open-source (current: Ollama) | Limited/model-dependent | Because tool-calling reliability varies here, the Router node's **deterministic** mapping (Section 2.4) is not just a nice-to-have with this provider — it's what makes tool dispatch reliable even when the underlying model can't be trusted to emit a correct structured tool call itself |
| Amazon Bedrock | Native structured tool calling | The project already has real Bedrock resources provisioned (per the base architecture assessment); a provider adapter is the only new work |
| Claude / GPT / Gemini | Native structured tool calling | Each needs one provider-adapter implementation behind the same interface; no graph or tool-catalog changes |

**Principle, restated from the Governance extension:** the Planning Engine has zero dependency on, or awareness of, which model is driving the agent above it. It only ever receives fully-formed, validated tool calls — a model swap is entirely contained within the Planner/Synthesis nodes and the provider-adapter layer beneath them.

---

## 11. Deployment Strategy

### 11.1 Separate process vs. Flask integration

**MVP recommendation: run the agent in-process, inside the existing Flask backend**, as a new service module (e.g., `services/agent_service.py`) that the graph's tool layer calls directly — the same service-layer functions the Flask routes already call, not a second HTTP round-trip back into the same process. This preserves the "tools call backend APIs, never repositories directly" rule in spirit (the tool layer never imports a repository or a DynamoDB client) while avoiding needless network overhead for a single-process deployment. This also matches the project's current reality: one Flask monolith, no microservices, no CI/CD for multi-service deployment yet (per the base architecture assessment) — introducing a second deployable process now would be a new architecture decision this design doesn't make unilaterally.

### 11.2 Concurrency

The current Flask dev server is blocking; LLM calls (especially cloud providers) are multi-second, I/O-bound operations. Recommendation: the production WSGI server this project already owes itself (flagged in the base assessment's platform-hardening roadmap) should run multiple workers/threads so one manager's in-flight agent conversation doesn't stall other requests. LangGraph's own execution is stateless per invocation — state is passed in and returned, not held in a process global — so this requires no change to the graph itself, only to how the process is served.

### 11.3 Scalability and future microservice migration

Because tool calls already treat the backend as "an API," extracting the agent into its own microservice later is additive, not a rewrite: the tool layer's calls become real HTTP calls instead of in-process function calls, and nothing about the graph, prompts, or tool catalog changes. The trigger for that migration should be a concrete need — independent scaling from the main backend, or a provider requiring different infrastructure (e.g., a GPU-hosted open-source model) — not a default assumption.

One piece of state does need a home independent of process memory even in the MVP shape: **session/conversation memory** (Section 5) must survive a worker restart or horizontal scale-out. Recommendation: a small session store following this project's existing repository pattern (e.g., an `AgentSessions` table, same CRUD shape as `EmployeeChemistryRepository`/`BranchRepository`) rather than in-memory dictionaries. This is flagged as a new, small entity needed at implementation time — not fully designed here, since its shape depends on exactly which state fields from Section 2.3 need to survive a restart versus which are fine to reconstruct per-turn.

### 11.4 Production recommendation

Start in-process (11.1) with a real WSGI server (11.2) and an external session store (11.3). Revisit extraction to a separate service only once traffic or provider requirements actually demand it — consistent with this project's established discipline of not introducing infrastructure ahead of a concrete need.

---

## 12. Future Roadmap

Kept realistic and explicitly built on the data and infrastructure this design already produces — not a list of unrelated new systems.

- **Proactive recommendations** — surface a warning (e.g., "next week looks understaffed Thursday evening") before being asked, built directly on `risk_summary`/`unfilled_shifts` data the Planning Engine already computes.
- **Autonomous schedule optimization** — auto-selecting "Optimal Balanced" for low-risk weeks, gated behind an explicit, manager-configurable opt-in. This directly touches the Human-in-the-loop principle (Governance extension, Section 17 addendum) and must not become a default behavior without a separate decision.
- **Anomaly detection** — flagging unusual sales or cash-issue patterns at completed-week import time, before they silently propagate into Digital Twin or Chemistry updates.
- **Multi-branch optimization** — extending the Planning Engine's current single-branch, single-week scope to cross-branch employee sharing. A genuinely new capability requiring its own design pass; listed here as a direction, not a commitment.
- **Demand forecasting** — a natural convergence point with the ML shadow-mode pipeline already designed in `docs/step14a_ml_architecture_design.md`, once that pipeline is promoted out of shadow mode.
- **Reinforcement learning** — long-horizon and speculative; realistically contingent on enough predicted-vs-actual history (Section 7.3) accumulating first to have anything to learn from.
- **Conversational analytics** — multi-turn "why did this change" drill-down, reusing the same tool catalog against deeper Twin/Chemistry history rather than introducing a new retrieval system.

---

## Summary

This document specifies the LangGraph agent's graph, state, tool catalog, prompts, memory boundaries, Langfuse instrumentation, evaluation workflow (including a concrete predicted-vs-actual design that resolves the open question from the Governance extension), feedback pipeline, guardrail enforcement points, model-agnosticism seam, and deployment shape. Three items are explicitly flagged as needing a follow-up decision at implementation time, not resolved here: (1) whether `PredictSales`/`PredictGrossProfit`/`StaffingWarnings` get dedicated read-only endpoints or stay composed from `GenerateSchedule` output, (2) the exact shape of the `AgentSessions` store, and (3) whether an explicit "reject" manager action is added versus relying on the implicit not-selected signal. Everything else is designed in full. No code has been written.
