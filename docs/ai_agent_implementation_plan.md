# Sunday AI Agent — Implementation Plan

**Status:** Planning only. No production code written or modified. This plan applies the four implementation decisions given after `docs/ai_agent_technical_design.md` was approved, and is grounded directly against the current repository — every claim below was checked against real files, not assumed.

## Applied implementation decisions (recap + verification findings)

| # | Decision | Verification performed | Result |
|---|---|---|---|
| 1 | No dedicated `PredictSales`/`PredictGrossProfit`/`StaffingWarnings` endpoints unless proven necessary | Read `weekly_scheduling_service.py`'s `_build_schedule` return value (lines 649–683) | **Confirmed unnecessary.** `predicted_weekly_sales_ils`, `predicted_weekly_gross_profit_ils`, and `risk_summary`/`unfilled_shifts` are already present on every `GenerateSchedule` response. Compose from it; no new endpoints (Section 1.2, Section 6) |
| 2 | New `AgentSessions` DynamoDB table, TTL via `expires_at`, compact fields only | Read `create_tables.py`, `digital_twin_repository.py`, grepped for existing TTL usage | **New work.** No table in this project uses DynamoDB TTL today (zero matches) — this is the first. Design in Phase 1 |
| 3 | Explicit reject action + 6-state lifecycle (generated/viewed/selected/published/rejected/expired) | Read `weekly_schedule_recommendation_repository.py` in full | **Confirmed gap.** Today only `candidate`/`selected` (schedule) and `generated`/`schedule_selected` (cycle) exist — no `reject()`, no `published`, no `viewed`, no `expired`. New work in Phase 7 |
| 4 | Reuse existing identifiers for predicted-vs-actual join; no new prediction table unless proven insufficient | Read `weekly_scheduling_service.generate_schedules()` (lines 792–821) for exact field names | **Confirmed sufficient** — all five requested join keys exist and are reliable (detailed in Section 1.2 and Phase 9). No new table needed |

---

## 1. Current-State Codebase Assessment

### 1.1 Flask application structure

`backend/app.py` is a single-file monolith — no blueprints, ~40 routes declared directly against one `Flask(__name__)` instance. Every route is a thin wrapper: parse request, call a `backend/services/*.py` function, `jsonify` the result. Business logic never lives in `app.py` itself. Persistence is one class per DynamoDB table under `backend/repositories/`. This plan's Section 2 recommends introducing the *first* Flask Blueprint at this point (for the new `/ai-agent/*` routes), rather than adding a fifth undifferentiated block to an already-large file.

### 1.2 Planning endpoints (grounded against `weekly_scheduling_service.py` and `app.py`)

| Endpoint | Service function | Key response fields (verified) |
|---|---|---|
| `POST /weekly-schedules/generate` | `generate_schedules()` | `scheduling_cycle_id`, `schedule_id`, `branch_id`, `branch_city`, `week_start`, `week_end`, `objective` (`"optimal_balanced"`/`"financial_balanced"`), `engine_version` (`"2.0"`), `dimension_scores`, `predicted_weekly_sales_ils`, `predicted_weekly_gross_profit_ils`, `minimum_threshold_check`, `risk_summary`, `unfilled_shifts`, `status` (`"candidate"`) |
| `GET /weekly-schedules/cycles`, `.../cycles/<id>` | `list_cycles()`, `get_cycle_with_schedules()` | Cycle groups its 2 alternatives |
| `GET /weekly-schedules/<schedule_id>` | `get_schedule()` | Full schedule detail |
| `POST /weekly-schedules/<schedule_id>/select` | `select_schedule()` | Flips schedule `status → "selected"`, cycle `status → "schedule_selected"`; hardcoded `selected_by: "Manager"` sent from `WeeklyScheduleModal.jsx:206` |
| `GET /weekly-schedules/<schedule_id>/export` | `export_schedule_csv()` | CSV matching the historical `shifts.csv` schema |

**This directly evidences Decision #1's finding:** `predicted_weekly_sales_ils`, `predicted_weekly_gross_profit_ils`, `risk_summary`, and `unfilled_shifts` are already fields on every `GenerateSchedule` response — a manager (or the agent) asking "what's the predicted sales for this week" or "any staffing warnings" is answerable by generating (or reading an already-generated) schedule, not by a new endpoint.

**This also evidences Decision #3's gap:** the only status values that exist anywhere today are `candidate`/`selected` (schedule) and `generated`/`schedule_selected` (cycle) — confirmed by reading the repository in full. There is no `reject()` method, no `"published"`, `"viewed"`, or `"expired"` value anywhere.

### 1.3 Employee endpoints

`GET /employees`, `GET /employees/<id>`, `GET /employees/<id>/twin`, `DELETE /employees/<int:employee_id>`, plus onboarding routes (`/onboarding/questionnaire`, `/onboarding/start`, `/onboarding/<id>/answers`). Backed by `employee_repository.py`, `digital_twin_repository.py`, `employee_onboarding_service.py`.

### 1.4 Simulation endpoints

`POST /virtual-shift-simulation/run`, `POST /virtual-shift-simulation/run-from-schedule/<schedule_id>`, `GET /virtual-shift-simulation`, `GET /virtual-shift-simulation/<id>`, `POST /virtual-shift-simulation/<id>/resolve`, `POST /virtual-shift-simulation/<id>/apply-corrections`. Backed by `virtual_shift_simulation_service.py`, which computes `team_score` and `overall_simulation_score` (burnout- and coverage-weighted).

### 1.5 Authentication/authorization mechanisms — blocking gap

**Verified: none exist server-side.** A grep across `app.py` for `password|auth|token|Authorization|jwt|session` (case-insensitive) returned zero matches. The only access control anywhere in the application is a client-side hardcoded `password === "manager"` string gate in `EmployeeSection.jsx`, and the hardcoded literal `selected_by: "Manager"` string `WeeklyScheduleModal.jsx` sends on schedule selection — neither is a real identity.

**This is the plan's single largest blocker**, called out again at the end of this document: the technical design's authorization guardrail layer (branch ownership, employee visibility, per-user permissions) has no `user_id` concept anywhere in the backend to check against. Phase 5 documents the MVP workaround (a single hardcoded "trusted operator" identity) and this gap is flagged as a blocking decision, not silently designed around.

### 1.6 DynamoDB access layer

`backend/services/dynamo_client.py` exposes `get_dynamodb_resource()`/`get_dynamodb_client()`, switching between DynamoDB Local and real AWS via one `DYNAMODB_ENDPOINT_URL` env var. `backend/repositories/_dynamo_helpers.py` provides the shared `build_set_update()` used by every repository's `update()`. `backend/utils/dynamo_serialization.py` provides `to_dynamo()`/`from_dynamo()`. `backend/repositories/exceptions.py` provides `ItemAlreadyExistsError`/`ItemNotFoundError`. The pattern is uniform across all 14 existing repositories: constructor takes an optional `table_name` override (for test isolation), `get`/`list_all`/`create`/`update` methods, `ConditionExpression`-based existence checks. `backend/scripts/create_tables.py` holds every table definition in one `TABLE_DEFINITIONS` list, all `PAY_PER_REQUEST`, no GSIs, **no table anywhere uses TTL today** (verified by grep).

### 1.7 Current frontend integration points

No router — `App.jsx` is a single-page shell toggling full-screen modals via local `useState`. `AIAssistant.jsx` calls `/ai-assistant/ask`, `/ai-assistant/status`, `/ai-assistant/context-options` — there is no session concept; `conversation_history` is a plain array kept in React component state and replayed in full on every request (the client is the *only* place any conversation history lives today — this is exactly what `AgentSessions` (Phase 1) replaces). `vite.config.js` proxies one path prefix per feature area to `127.0.0.1:5000`; a new agent surface needs one more entry.

### 1.8 Existing tests

46 files under `backend/tests/`, all built on `conftest.py`'s DynamoDB-Local-backed fixtures (`Test<Name>`-prefixed tables, autouse `seeded_branches`/`isolated_chemistry_repo` fixtures). `test_ai_assistant_service.py`, `test_ai_context_builder.py`, and `test_ollama_client.py` already exist and establish the pattern of mocking `ollama_client.chat()` rather than calling a real model — the same pattern this plan's agent tests reuse (Section 11).

### 1.9 Configuration and environment-variable patterns

`.env`/`.env.example` holds AWS credentials, `S3_BUCKET_NAME`, `DYNAMODB_ENDPOINT_URL`, `MIGRATION_DATA_DIR`, and the Ollama block (`OLLAMA_BASE_URL`, `OLLAMA_MODE`, `OLLAMA_LOCAL_MODEL`, `OLLAMA_CLOUD_MODEL`, `OLLAMA_TIMEOUT_SECONDS`). `backend/config/*.json` holds versioned business-rule config read at call time (`questionnaire_catalog.json`, `questionnaire_scoring_rubric.json`, `staffing_requirements.json`, `objective_weights.json`, `scheduling_constraints.json`) — new agent config (prompt versions, guardrail thresholds) should follow this exact convention rather than inventing a second mechanism. `backend/requirements.txt` is minimal and unpinned (`flask`, `flask-cors`, `pandas`, `boto3`, `python-dotenv`, `requests`); `requirements-dev.txt` adds `pytest`; `requirements-ml.txt` adds `scikit-learn`/`joblib`. **No LangGraph, LangChain, or Langfuse dependency exists yet** — all net new.

---

## 2. Recommended Deployment Location

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| Inside current Flask backend | Zero new deployable; reuses existing service functions in-process (no network hop); matches the project's current single-process reality; fastest to ship | Flask's dev server is blocking by default — a slow LLM call can stall other requests until a real WSGI server is in place | **MVP recommendation** |
| Separate Python service (own process, own deps, calls backend over HTTP) | Clean isolation; independently scalable/deployable | A second deployable to build, run, and monitor before there is any concrete need — this project has no CI/CD yet; doubles local dev setup for zero MVP benefit | Not recommended yet |
| Separate process sharing backend code (imports `backend/services` directly, its own long-running process) | Isolates blocking LLM calls from Flask's request thread without a network hop; a real middle ground | Still two processes to run locally; must guard against becoming a second copy of business logic | Right *next* step, not needed now |

**MVP recommendation:** in-process, as a new `backend/agent/` package plus a new `backend/services/agent_service.py` entry point, exposed through a new Flask Blueprint (`/ai-agent/*`) — this is a deliberate, small, justified exception to "don't split `app.py` yet," since a fifth undifferentiated route block in an already-994-line file is worse than introducing the blueprint boundary exactly when new routes need a home.

**Production recommendation:** promote to a separate process sharing backend code once either (a) LLM latency measurably degrades other request handling under real concurrent load, or (b) a provider needs infrastructure the Flask host can't offer (e.g., a GPU-hosted open-source model). Until then, stay in-process, consistent with this project's established discipline of not introducing infrastructure ahead of a concrete need.

---

## 3. Workstream Breakdown

1. **Agent foundation** — `backend/agent/` package skeleton, dependency additions, config loading.
2. **LangGraph state and graph** — `AgentState` schema, node wiring, conditional edges.
3. **Backend tool adapters** — one adapter per catalog tool, calling existing service functions.
4. **AgentSessions persistence** — table, repository, TTL, load/save around graph invocation.
5. **Langfuse integration** — SDK wiring, trace/span instrumentation, metadata allowlists.
6. **Guardrails** — input/authorization/tool/output layers.
7. **Model provider abstraction** — interface generalizing `ollama_client.py`, first adapter.
8. **Frontend chat integration** — session-aware chat surface.
9. **Evaluation datasets and runners** — offline suite, online sampling, predicted-vs-actual join.
10. **Manager feedback** — reject action, 6-state lifecycle, rating capture.
11. **Testing** — per Section 11 below.
12. **Documentation** — close out flagged decisions, update README/env docs.

---

## 4. Phase Sequencing

### Phase 0 — Dependencies & Agent Package Scaffolding

| | |
|---|---|
| Objective | Stand up `backend/agent/` and add new dependencies with zero behavior yet |
| New files | `backend/requirements-agent.txt` (mirrors the additive pattern of `requirements-ml.txt`), `backend/agent/__init__.py`, `backend/agent/config.py` |
| Modified files | `.env.example` (new agent env vars, empty placeholders) |
| Dependencies | None |
| Tests | Import smoke test; config loads without throwing when env vars are absent (mirrors the defensive pattern already used for Ollama-unavailable handling) |
| Acceptance criteria | `pip install -r requirements-agent.txt` succeeds; `python -c "import agent"` succeeds; no existing test breaks |
| Risks | This project's dependencies are unpinned everywhere else — pin versions in this *new* file specifically, without touching the existing unpinned files (a larger pinning cleanup is out of scope here) |

### Phase 1 — AgentSessions Persistence

| | |
|---|---|
| Objective | Implement the `AgentSessions` table + repository (Decision #2), fully independent of the graph — mirrors how the `Branch` entity shipped standalone before later work depended on it |
| New files | `backend/repositories/agent_session_repository.py`, `backend/tests/test_agent_session_repository.py` |
| Modified files | `backend/scripts/create_tables.py` (new `AgentSessions` entry, HASH key `session_id`; first table needing `update_time_to_live()` after creation — an additive, optional step, not a rewrite of the shared table-creation helper), `backend/tests/conftest.py` (new `agent_session_repo` fixture, mirroring `chemistry_repo`) |
| Fields | `session_id` (HASH, S), `user_id`, `branch_id`, `selected_week`, `conversation_summary` (a rolling text summary, not raw message history), `planning_context` (small dict: last intent, last `schedule_id`/`scheduling_cycle_id` referenced), `recent_tool_context` (short, capped list of `{tool_name, timestamp, result_summary}` — summaries, not full payloads), `created_at`, `updated_at`, `expires_at` (epoch seconds, the TTL attribute) |
| Explicit non-goals (per Decision #2) | No raw LangGraph state blob. No embedded Digital Twin, Chemistry, employee, or schedule payloads — only identifiers and short summaries |
| Dependencies | Phase 0 |
| Tests | Repository CRUD; `expires_at` present and a plausible future epoch on every `create()` |
| Acceptance criteria | Table creates idempotently alongside the existing 14; a session fetched by `session_id` from a fresh repository instance round-trips correctly (same proof pattern every other repository test already uses) |
| Risks | DynamoDB Local's TTL emulation is best-effort and delayed (documented AWS behavior) — acceptance criteria test that `expires_at` is set correctly, not that Local actually deletes the item by a given time |

### Phase 2 — Backend Tool Adapters (no graph yet)

| | |
|---|---|
| Objective | Implement every tool from the technical design's catalog as a plain, directly callable function wrapping existing services — usable and testable with zero LLM/graph involvement |
| New files | `backend/agent/tools/employee_tools.py` (`GetEmployee`, `CompareEmployees`, `ExplainEmployee`'s data half), `backend/agent/tools/planning_tools.py` (`GenerateSchedule`, `CompareAlternatives`, `ExplainSchedule`, `RunSimulation`), `backend/agent/tools/business_tools.py` (`BranchSummary`, `WorkforceHealth`, `StaffingWarnings` — composed from `GenerateSchedule`/dashboard data per Decision #1), `backend/agent/tools/registry.py` (the tool allowlist — the Tool Guardrail's enforcement point), `backend/tests/test_agent_tools.py` |
| Modified files | None — every tool calls existing service functions read-only or through their existing write paths; **this phase adding zero new backend routes is itself the proof that Decision #1 was followed**, not just planned |
| Dependencies | Phase 0 |
| Tests | Each tool tested directly against the same DynamoDB-Local test fixtures the rest of the suite already uses (e.g., the `GenerateSchedule` tool's test reuses `test_weekly_scheduling_service.py`'s existing seeding helpers) — no LLM, no mocking, since these are typed wrappers over already-tested service functions |
| Acceptance criteria | Every tool is callable directly, returns a schema matching the technical design, and raises a typed, catchable error on bad input — mirrors `ai_assistant_service.py`'s existing never-raises-past-a-clean-error contract |
| Risks | `CompareEmployees`/`StaffingWarnings` compositions might still surface a genuine API gap in practice — if so, document it here rather than quietly adding an endpoint mid-phase |

### Phase 3 — Minimal LangGraph Graph (stubbed model)

| | |
|---|---|
| Objective | Wire the MVP graph (Section 5) end-to-end with the LLM steps replaced by a deterministic stub — proves control flow, state threading, and the tool-execution loop before any real model is involved |
| New files | `backend/agent/state.py` (`AgentState` schema), `backend/agent/graph.py` (the `StateGraph` definition), `backend/agent/nodes/` (one module per node), `backend/tests/test_agent_graph.py` |
| Dependencies | Phase 0 (scaffolding), Phase 2 (tools the Tool Execution node calls) |
| Tests | Full graph invocation with the model stubbed — assert the exact node sequence and exact tool calls made for each of the 7 use cases in Section 6 |
| Acceptance criteria | A full turn (question in, structured response out) runs deterministically with no network/model dependency, fully testable in CI |
| Risks | State-schema churn once real prompts land in Phase 4 — keep `AgentState` fields minimal and additive |

### Phase 4 — Model Provider Abstraction + Real Model Wiring

| | |
|---|---|
| Objective | Replace the Phase 3 stub with a real model call, behind a provider interface generalizing `ollama_client.py`, defaulting to the existing local Ollama setup |
| New files | `backend/agent/providers/base.py` (interface), `backend/agent/providers/ollama_provider.py` (thin adapter delegating to the existing, unmodified `ollama_client.py`), `backend/tests/test_agent_providers.py` |
| Modified files | `backend/agent/nodes/synthesis.py` (now calls the provider interface instead of the stub; see Section 5 for why the Planner/Router collapse means this is the *only* LLM-calling node in the MVP graph) |
| Dependencies | Phase 3 |
| Tests | Provider interface tested against a fake/mock provider (no live call in CI); one opt-in, skip-by-default integration test against a real local Ollama daemon, matching `conftest.py`'s existing `pytest.skip(...)` pattern for unreachable DynamoDB Local |
| Acceptance criteria | The graph produces real, non-canned answers against a running local Ollama instance; swapping `ollama_provider` for another implementation requires no change to `graph.py` or any node |
| Risks | Local model's structured-output reliability may be weak — this is exactly why Section 5's router stays deterministic rather than LLM-driven for v1 |

### Phase 5 — Guardrails

| | |
|---|---|
| Objective | Implement the four guardrail layers as concrete checks at concrete node boundaries |
| New files | `backend/agent/guardrails/input_guardrails.py`, `authorization_guardrails.py`, `tool_guardrails.py`, `output_guardrails.py`, `backend/tests/test_agent_guardrails.py` |
| Modified files | `backend/agent/nodes/entry.py`, `tool_execution.py`, `evaluation.py` (call the relevant guardrail module at each boundary) |
| Dependencies | Phase 3 (graph must exist), Phase 4 (output guardrails validate against real model output, though buildable against the Phase 3 stub too) |
| Tests | Adversarial-input cases (injection strings, cross-branch data requests, malformed tool args, timeout-triggering calls), each asserting a rejected outcome and a logged guardrail event |
| Acceptance criteria | Every check in the technical design's Section 21 table has at least one automated test proving it fires |
| Risks | **Authorization guardrails have no real identity to check against until Section 1.5's gap is resolved.** For MVP, branch/employee-visibility checks run against a single hardcoded "trusted operator" identity, explicitly documented as a stand-in — not a real multi-tenant authorization system (this is a blocking decision, see the end of this document) |

### Phase 6 — Langfuse Integration

| | |
|---|---|
| Objective | Instrument every node and guardrail checkpoint with Langfuse traces/spans |
| New files | `backend/agent/observability/tracing.py` (thin wrapper — start trace, start/end span, attach metadata — isolated the same way `ollama_client.py` isolates the model provider), `backend/tests/test_agent_tracing.py` |
| Modified files | `backend/agent/config.py` (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`), `.env.example`, each node module (wrap execution in a span) |
| Dependencies | Phases 3–5 |
| Tests | Tracing wrapper tested against a mock Langfuse client (no live network call in CI); assert the exact metadata allowlist (Section 7) is attached to every span; assert no employee-sensitive payload leaks into trace-level metadata |
| Acceptance criteria | A real turn against a running Langfuse instance produces one trace with the expected span tree, visible in the Langfuse UI |
| Risks | The easy default mistake is over-attaching data ("just dump everything for debuggability") — an explicit per-span-type metadata allowlist is required, not a blanket capture |

### Phase 7 — Manager Feedback + Recommendation Lifecycle

| | |
|---|---|
| Objective | Implement Decision #3's reject action and 6-state lifecycle, plus rating capture |
| Modified files | `backend/repositories/weekly_schedule_recommendation_repository.py` (new `reject(schedule_id, rejected_by=None, reason=None)` mirroring `select()`; status vocabulary expands to `{generated, viewed, selected, published, rejected, expired}` — `"generated"` replaces `"candidate"` as the initial value), `backend/services/weekly_scheduling_service.py` (new `reject_schedule()` mirroring `select_schedule()`), `backend/app.py` (new `POST /weekly-schedules/<schedule_id>/reject`), `frontend/src/components/WeeklyScheduleModal.jsx` (reject button next to select) |
| Explicit constraint (Decision #3) | `reject()` only ever transitions status to `"rejected"` — it never touches `ShiftPerformance` or any completed-shift-history path, and a rejected schedule is never treated as published |
| Note on `"published"` | True publishing (PNG generation, S3 archive, WhatsApp) belongs to the separate n8n/Publish workstream, out of scope here. This phase only adds the `"published"` *value* to the vocabulary so it's forward-compatible — the AI Agent never sets it |
| Dependencies | None from the agent workstreams — a plain backend change, can run in parallel with Phases 0–6 |
| Tests | `reject()` mirrors every existing `select()` test (reject a `generated` schedule, reject an already-`selected` one, reject a non-existent `schedule_id`); confirm a rejected schedule is absent from any completed-shift or predicted-vs-actual "actual" path |
| Acceptance criteria | `POST /weekly-schedules/<id>/reject` works exactly like `/select` does today; the status enum is exactly the 6 named values everywhere it's checked |
| Risks | Renaming `"candidate"` → `"generated"` is a rename, not just an addition — grep every call site (repository, service, frontend) before landing, the same discipline used for the earlier role-taxonomy migration |

### Phase 8 — Frontend Chat Integration

| | |
|---|---|
| Objective | Give the agent a session-aware chat surface |
| New/modified files | Likely a new `AgentChat.jsx` (the agent already tracks branch/week/schedule context server-side via `AgentSessions`, so the manual context-type/context-id picker `AIAssistant.jsx` requires today isn't needed); `vite.config.js` (new `/ai-agent` proxy entry); `App.jsx` (wire it in) |
| Dependencies | Phase 3 minimum; realistically also Phase 6 (session_id round-trips meaningfully) and Phase 7 (a chat-originated schedule can be rejected/rated from the same surface) |
| Tests | Manual smoke test only, per this project's established practice for UI changes |
| Acceptance criteria | A multi-turn conversation carries branch/week context across turns without re-selecting it every time |
| Risks | Ship `AgentChat.jsx` additively alongside the untouched `AIAssistant.jsx` rather than a hard cutover, until the deterministic router's coverage is proven in practice |

### Phase 9 — Evaluation Framework

| | |
|---|---|
| Objective | Implement the offline dataset/runner, online sampling hooks, and the predicted-vs-actual join (Decision #4) |
| New files | `backend/agent/evaluation/offline_dataset.py`, `offline_runner.py`, `online_hooks.py`, `predicted_vs_actual.py`, `backend/tests/test_agent_evaluation.py` |
| Modified files | `backend/services/weekly_performance_service.py` (one new call at the end of `import_weekly_performance()` triggering the join for the branch/week just imported — mirrors exactly how the Employee Chemistry update was wired in previously) |
| **Verified join keys** | `branch_id` ✓, `week_start` ✓, `schedule_id` ✓ (unique HASH key), planning strategy ✓ (field is named `objective`, not `planning_strategy` — a naming note, not a gap), version marker ✓ (`engine_version`; there is no separate incrementing `schedule_version` distinct from it, and none is needed). **No genuine schema gap — the Decision #4 fallback (a new prediction table) is not required** |
| Dependencies | Phase 6 (logs scores to Langfuse), Phase 7 (needs `"selected"`/`"published"` to know which schedule per cycle to evaluate) |
| Tests | Offline runner tested against the canned scenario set with the Phase 3 stub provider (fast, no live model); join tested with synthetic schedule + completed-week records, mirroring `test_employee_chemistry_service.py`'s synthetic-frames fixture pattern |
| Acceptance criteria | The offline suite runs repeatably and produces a pass/fail per scenario |
| Risks | LLM-judge scoring (as opposed to cheap rule-based checks) has real cost/latency — must be explicitly sampled, never run on every request |

### Phase 10 — Model Selection Experiment

| | |
|---|---|
| Objective | Run the model-comparison experiment using Phase 9's evaluation harness, rather than choosing a production model on preference |
| New files | One provider adapter per additional candidate model, `backend/agent/evaluation/model_comparison.py` (runs the offline suite once per candidate, tabulates results) |
| Dependencies | Phase 4 (provider interface), Phase 9 (evaluation harness) |
| Tests | Reuses Phase 9's offline runner; asserts the comparison report contains every required metric |
| Acceptance criteria | A written comparison table exists (a deliverable, not a passing test) covering at least one strong hosted model, one lower-cost hosted model, and (environment permitting) one open-source model, with a written recommendation |
| Risks | Hosted-model API costs during the experiment — cap the offline suite's size for a fixed, known budget |

### Phase 11 — Documentation & Hardening

| | |
|---|---|
| Objective | Close the loop on flagged decisions, update docs, final Definition-of-Done pass |
| Modified files | `docs/ai_agent_technical_design.md` (mark previously-flagged open decisions resolved, with a pointer to which phase resolved them), `README.md`/`CLAUDE.md` (new env vars, `backend/agent/` package, how to run the offline suite) |
| Dependencies | All prior phases |
| Tests | Full backend suite run clean, once, alone — per this project's established lesson about never running concurrent pytest processes against the shared local DynamoDB |
| Acceptance criteria | Every Definition of Done bullet (Section 12) checked off with evidence |
| Risks | Scope creep at the finish line — this phase is cleanup/verification only |

---

## 5. LangGraph MVP

The first implementation uses a **simpler** graph than the full technical design's 7-node version, and this simplification is deliberate, not an oversight:

```
Input Guardrail
  → Deterministic Router
  → Tool Execution
  → Response Synthesis        (the only LLM call in the MVP graph)
  → Output Guardrail
  → Trace and Evaluation
  → Final Response
```

**Why the Planner and Routing nodes collapse into one deterministic step for v1:** the full technical design splits "classify intent" (an LLM call) from "map intent to tool calls" (deterministic). For the MVP, the *initial supported use cases* (Section 6) are a small, fixed, well-understood set — a deterministic pattern classifier (matching on the shape of the question against the 7 known intents) can select the right tool sequence directly, with no LLM call needed before tool execution. This is not a permanent architectural choice — it directly follows from the Section 10 concern (local model tool-calling/structured-output reliability is inconsistent) and is explicitly the kind of thing a later phase can upgrade (reintroducing an LLM Planner node once the deterministic router's coverage limits are actually felt in practice, not preemptively).

**No multi-agent architecture, no autonomous execution:** the MVP graph has exactly one agent, one linear path (with the Tool Execution step able to make more than one tool call per turn, but never spawning a second agent or sub-graph), and never acts without a user-initiated turn — there is no scheduled/background trigger anywhere in this plan.

**State needed for the MVP** (a reduced slice of the technical design's full Section 2.3 schema, scoped to exactly what the 7 use cases in Section 6 require): `session_id`, `branch_id`, `selected_week`, `tool_call_log` (this turn), and `planning_context` (carrying the last `schedule_id`/`scheduling_cycle_id` referenced — needed from day one, since "explain schedule alternatives" and "run simulation" are two of the seven initial use cases and both benefit from referencing a schedule generated earlier in the same conversation without re-generating it).

---

## 6. Initial Supported Use Cases

| Use case | Tool(s) | Category |
|---|---|---|
| Get information about an employee | `GetEmployee` | Read-only |
| Compare two employees | `CompareEmployees` | Read-only |
| Explain an employee recommendation | `ExplainEmployee` | Read-only (pure synthesis over already-retrieved data) |
| Generate a weekly schedule | `GenerateSchedule` | **Planning** — persists a `WeeklyScheduleRecommendation`, but never publishes |
| Explain schedule alternatives | `ExplainSchedule` / `CompareAlternatives` | Read-only over already-generated data |
| Run an existing simulation | `RunSimulation` | **Planning** — persists a `ShiftSimulation`, never publishes |
| Answer general workforce-planning questions | `BranchSummary` / `WorkforceHealth` | Read-only |

**Read-only tools:** `GetEmployee`, `CompareEmployees`, `ExplainEmployee`, `ExplainSchedule`, `CompareAlternatives`, `BranchSummary`, `WorkforceHealth`.

**Planning tools:** `GenerateSchedule`, `RunSimulation` — both write, but only ever to draft/candidate data, never to completed-shift history.

**Publish/write tools exposed to the agent in this phase: none.** The agent has zero access to any endpoint that marks a schedule `"published"` or writes to `ShiftPerformance`/completed-shift history. Publishing remains a human-approved n8n workflow, exactly as instructed — this is enforced structurally by the tool registry/allowlist (Phase 2, Phase 5's Tool Guardrail layer), not by convention alone.

---

## 7. Langfuse Implementation Plan

Support for traces, spans, sessions, prompt versions, model name/version, token I/O, latency, tool calls, errors, estimated cost, evaluation scores, and user feedback is designed in full in `docs/ai_agent_technical_design.md` Section 19/Section 6 and implemented in Phase 6 above. This section fixes the exact metadata contract.

**Attached to every trace (fixed allowlist):** `user_id`, `session_id`, `branch_id`, `selected_week`, `intent`, `tool_name`, `model`, `prompt_version`, `success_or_failure`.

**The "no employee-sensitive data" rule, applied precisely:** this restricts the *fixed, cross-cutting* trace-level metadata above to identifiers only — it does not forbid tool-call spans from carrying their actual output (that is the entire point of "tool call tracing" as a requirement). Tool-call spans may carry `employee_id` references and already-aggregate business metrics (e.g., Digital Twin category scores), but never raw questionnaire answers or anything not already surfaced through an existing API response. In short: identifiers-only at the trace level, existing-API-shaped data at the span level — never a second, richer copy of sensitive data invented just for tracing.

---

## 8. Guardrail Implementation Plan

Layered exactly as specified, concretized against this codebase in Phase 5 above:

- **Input layer** — prompt injection detection, jailbreak pattern detection, unsupported-scope detection, malicious tool-instruction detection.
- **Authorization layer** — user identity, branch access, employee visibility, tool permissions. **Blocked on Section 1.5's identity gap for anything beyond a single hardcoded MVP operator identity** (see blocking decisions, below).
- **Tool layer** — strict schemas (the technical design's typed tool catalog), an explicit allowlist (`backend/agent/tools/registry.py`), parameter validation, per-call timeouts, and a hard read/write separation (Section 6's table is the source of truth for which tools are which).
- **Output layer** — grounded-answer validation (every fact traced to a tool output), sensitive-data filtering, confidence-aware wording (using existing `profile_confidence` Twin data), fabricated-employee-fact prevention.

**Open-source guardrail component evaluation** (per the request — evaluated, not defaulted to):

| Option | Fit | Recommendation |
|---|---|---|
| NeMo Guardrails | Full-featured, opinionated, heavier dependency (Nvidia-maintained, its own DSL) | Not justified for v1 — this project's guardrail needs are narrow and well-defined enough to implement directly |
| Guardrails AI | Python-native, schema/validator-based | Closer fit, but still a dependency for what a handful of explicit functions already cover |
| LLM-Guard | Narrow, composable input/output scanners (prompt injection, PII detection) | The best-fitting *if* the deterministic heuristics below prove insufficient — worth revisiting then, not now |

**Recommendation for v1:** implement all four layers as small, explicit, directly-testable Python functions (regex/keyword heuristics for injection/jailbreak patterns, plus the grounding-check logic already designed) — consistent with this project's demonstrated preference throughout its entire history for grounded, minimal, explicit logic over adopting a framework where a direct check suffices. Add a scoped OSS dependency (LLM-Guard, most likely) only if and when the deterministic checks are shown to miss real cases in practice.

---

## 9. Evaluation Implementation Plan

Offline (curated dataset covering employee-information, comparison, tool-routing, explanation, prompt-injection, and hallucination scenarios), online (tool success rate, groundedness, usefulness, manager feedback, rejection rate, latency, token usage, cost per request), and predicted-vs-actual (sales/profit error, staffing outcome, selected-vs-rejected analysis) are all implemented in Phase 9. Framework fit, decided per category rather than adopting one framework wholesale:

| Category | Recommended framework | Why |
|---|---|---|
| Tool-selection / routing correctness | **OpenEvals** | Has built-in trajectory evaluators purpose-built for "did the agent call the right sequence of tools" — a direct fit, no adaptation needed |
| Hallucination / groundedness / explanation quality | **DeepEval** | Its hallucination and `G-Eval` custom-criteria metrics are not RAG-specific and fit "is this explanation grounded in the tool outputs it cites" directly |
| Retrieval-quality metrics (context precision/recall, etc.) | **Ragas — not recommended** | Ragas's core metrics are built around vector-retrieval/RAG pipelines. This system has no semantic-search/vector-retrieval component at all — every "retrieval" here is a structured tool call against a typed backend API. Forcing Ragas's retrieval metrics onto this architecture would measure the wrong thing; this directly satisfies the request's "do not force RAG-specific metrics onto non-RAG workflows" |
| Predicted-vs-actual business evaluation | **None of the three — plain statistics** | Sales/profit prediction error is a numeric MAE/MAPE calculation (Phase 9's `predicted_vs_actual.py`), logged to Langfuse as a score. No LLM-eval framework adds value here |

---

## 10. Model Selection Experiment

Implemented in Phase 10, gated on Phase 9's evaluation harness existing first (so the comparison is run through the same offline suite, not judged subjectively). Compares at least one strong hosted model, one lower-cost hosted model, and — environment permitting — one open-source model, across tool-selection accuracy, structured-output reliability, explanation quality, latency, token usage, cost, and guardrail compliance. The specific hosted models are deliberately left unnamed here — that choice depends on what's actually authorized/budgeted when Phase 10 starts, and naming one now would be exactly the kind of preference-based choice this section exists to avoid.

---

## 11. Testing Strategy

| Test type | Phase | Notes |
|---|---|---|
| Unit tests for routing | 3 | Assert exact tool-call sequence per canned intent |
| Unit tests for tool adapters | 2 | Against real DynamoDB-Local test fixtures, no LLM |
| Session persistence tests | 1 | CRUD + `expires_at` correctness |
| Guardrail tests | 5 | Adversarial-input corpus, one case per check in Section 8's table |
| Mocked LLM tests | 3/4 | Stub provider for graph-control-flow tests; mock provider for the interface itself |
| Contract tests against backend APIs | 2 | Each tool adapter test *is* the contract test — a failure means the tool's assumed schema drifted from the service's real return shape |
| Evaluation regression tests | 9 | Offline suite run against the stub provider, fast and deterministic |
| Failure and timeout tests | 4/5 | Provider failure/fallback (mirroring `ai_assistant_service.py`'s never-raises discipline) + tool-call timeout enforcement |
| Langfuse instrumentation tests | 6 | Mock Langfuse client; assert exact metadata allowlist, assert no leakage |

**No test depends on a live paid model call by default** — mirrors `conftest.py`'s existing `pytest.skip(...)` pattern for an unreachable DynamoDB Local; the same skip-by-default pattern gates any real-Ollama or real-hosted-model integration test.

---

## 12. Definition of Done

| Requirement | Proven by |
|---|---|
| LangGraph flow works end-to-end | Phase 3 |
| Real backend tools are called | Phase 2 |
| No direct database access exists in the Agent | Phase 2 (tools call service functions, never repositories directly) |
| AgentSessions survive a backend restart | Phase 1 |
| Langfuse displays traces and token usage | Phase 6 |
| Input, authorization, tool, and output guardrails are active | Phase 5 |
| An offline evaluation suite can run repeatedly | Phase 9 |
| Manager feedback can be captured | Phase 7 |
| The frontend can conduct a contextual conversation | Phase 8 |
| Schedule publishing remains human-controlled through n8n | Phase 7 (agent has no `"published"`-setting capability), Section 6 (no publish tool in the catalog) |

---

## Recommended implementation phase order

0 → 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9 → 10 → 11, with **Phase 1 and Phase 7 eligible to run in parallel** with the 0→2→3 chain, since both are plain backend/repository work with no dependency on the graph itself.

## Estimated complexity per phase

| Phase | Complexity |
|---|---|
| 0 — Scaffolding | S |
| 1 — AgentSessions | S |
| 2 — Tool adapters | M |
| 3 — Minimal graph (stubbed) | M |
| 4 — Model provider + real wiring | M |
| 5 — Guardrails | M |
| 6 — Langfuse | M |
| 7 — Reject/lifecycle | S–M (the rename sweep is the main risk, not the new code) |
| 8 — Frontend chat | M |
| 9 — Evaluation framework | L |
| 10 — Model selection experiment | M (mostly experiment time/cost, not code) |
| 11 — Documentation & hardening | S |

## Blocking decisions

1. **No authentication/authorization identity exists anywhere in the backend today** (Section 1.5). The authorization guardrail layer cannot be a real multi-tenant control until this is resolved — Phase 5 ships against a single hardcoded operator identity as an explicit, documented stand-in. Deciding whether/when real auth lands is a decision for you, not assumed here.
2. **Langfuse hosting choice** (self-hosted vs. Langfuse Cloud) needs to be made before Phase 6 starts — affects `.env.example`'s `LANGFUSE_HOST` default and any data-residency consideration for trace content.
3. **Which hosted models are actually available/budgeted** for Phase 10's comparison — left unnamed in this plan on purpose (Section 10).

## Exact first implementation milestone

**Phases 0 + 1 + 2, together**: package scaffolding, `AgentSessions` persistence, and every backend tool adapter — fully built and fully tested with **zero LLM or graph involvement**. This is the safest possible starting unit: every piece is testable against the existing DynamoDB-Local fixtures the rest of the suite already uses, nothing depends on a model being available or reliable, and it directly de-risks the rest of the plan by proving the tool layer's schemas match reality before any graph or prompt is built on top of them.
