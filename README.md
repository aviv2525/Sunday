# Sunday

**AI-Assisted Workforce Planning Platform**

## Overview

Sunday is an AI-assisted workforce planning platform for multi-branch retail chains, built with Flask, React, Amazon DynamoDB, Amazon S3, Ollama, LangGraph, and Docker.

Every employee has a persistent **Digital Twin** — a scored profile that starts from a questionnaire and evolves as real operational data (completed shifts, sales, reliability) accumulates. Sunday uses these Twins to generate complete weekly work schedules, simulate their predicted business outcome before publishing them, and answer natural-language business questions grounded in real company data.

---

## Key Features

### Employee Lifecycle & Digital Twins

A manager creates an employee's profile; the employee completes a 26-question onboarding questionnaire, which generates their initial Digital Twin (8 scored categories: sales readiness, customer service, reliability, teamwork, initiative, availability, retention intent, physical readiness). As real weekly shift performance is imported, the four operationally-observable categories (sales readiness, customer service, reliability, physical readiness) blend from the questionnaire baseline toward observed performance — confidence grows with completed shifts, capped at 0.70 so the questionnaire origin is never fully erased.

### Weekly Workforce Planning

1. Managers upload employees' weekly shift availability, review it, and confirm it.
2. The **Planning Engine** deterministically generates 2–3 complete weekly schedule alternatives (Best Overall Balance / Highest Sales Potential / Lowest Operational Risk), using Digital Twin scores, historical branch/shift sales data, and employee chemistry.
3. The manager compares and selects one, then exports it as a `shifts.csv` — in the same format as the historical data, so it can be hand-edited and re-used.

### Virtual Shift Simulation

An independent simulator evaluates any weekly schedule — generated, hand-edited, or created from scratch — and predicts its business outcome: predicted sales, team performance, chemistry, staffing coverage, burnout/workload risk, and an overall score, each with a deterministic, explained formula. Validation catches unresolvable employee references with fuzzy name-matching suggestions, and separately flags availability conflicts for explicit manager approval.

### AI Business Assistant

Two complementary AI surfaces, both backed by **Ollama** (local model or Ollama Cloud's `gpt-oss:120b-cloud`, transparently proxied through the same local Ollama daemon — no separate cloud API key required):

- **Direct Q&A** — a single-turn assistant that answers natural-language questions about your business data (branch performance, employee chemistry, promotion candidates, cash discrepancies), grounded in real, uploaded operational data assembled by a context-builder layer.
- **AI Agent** — a multi-step **LangGraph** agent (router → tool execution → synthesis → evaluation → final response) with a registry of business/employee/planning tools, input/output/tool/authorization guardrails, DynamoDB-backed session memory, and full request tracing via **Langfuse**. Optionally, a request can be routed to a branch-specialist agent over an **n8n** webhook (one shared workflow serving the Eilat/Jerusalem/Beersheva branches), triggered explicitly from the assistant's agent selector.

### Machine Learning Foundation (shadow mode)

A historical-data ML pipeline reconstructs point-in-time Digital Twin features (avoiding leakage from future operational data) and trains baseline `scikit-learn` models to predict shift-level sales and risk. A shadow-mode scoring interface runs ML predictions alongside the deterministic engine for comparison — it does not yet affect any live recommendation.

### Platform Operations

An operational dashboard (KPIs, recent activity, system status), a Digital Twin Center (card-based employee browsing), and dedicated Infrastructure Status, Cloud Sync, and Automation Center pages give visibility into the platform's real state — every indicator reflects live application state, never a simulated one.

---

## Important Design Decision

Every score, prediction, and recommendation in Sunday is produced by **deterministic, documented formulas** over real data — not an LLM. The AI Assistant and AI Agent are used only for natural-language explanation, retrieval, and orchestration, never for scoring or scheduling decisions. This keeps every number explainable and reproducible.

---

## Technologies Used

| Component | Technology |
|---|---|
| Frontend | React 19 + Vite |
| Frontend Testing | Vitest + React Testing Library |
| Backend | Flask |
| Database | Amazon DynamoDB (DynamoDB Local for development) |
| Object Storage | Amazon S3 (raw CSV ingestion/caching) |
| AI Assistant (chat) | Ollama — local model or Ollama Cloud (`gpt-oss:120b-cloud`) |
| AI Agent (multi-step) | LangGraph orchestration graph + guardrails + tool registry |
| Agent Observability | Langfuse (tracing, disabled cleanly when no keys are set) |
| Workflow Automation | n8n (Docker) — branch-specialist agent routing, automation webhook |
| Data Processing | Pandas |
| Machine Learning | scikit-learn, joblib (shadow mode) |
| Backend Testing | pytest |
| Containerization | Docker / Docker Compose |
| AWS SDK | boto3 |

---

## Project Structure

```text
sunday/ (formerly salesinsight-ai)
├── backend/
│   ├── app.py
│   ├── agent/                # LangGraph AI Agent
│   │   ├── graph.py          # router -> tool_execution -> synthesis -> evaluation -> final_response
│   │   ├── nodes/
│   │   ├── tools/             # business, employee, planning tool registry
│   │   ├── guardrails/        # input, output, tool, authorization
│   │   ├── providers/         # Ollama provider
│   │   ├── observability/     # Langfuse tracing
│   │   └── evaluation/        # offline dataset + runner
│   ├── services/              # business logic: Digital Twins, scheduling, simulation, ML, platform status
│   ├── repositories/          # one class per DynamoDB table
│   ├── ml/                    # historical dataset builder, training pipeline, shadow-mode scoring
│   ├── scripts/                # migration, cleanup, and pipeline runner scripts
│   ├── config/                 # scoring rubrics, staffing requirements, scheduling constraints
│   └── tests/                  # pytest suite (~55 modules)
│
├── frontend/
│   └── src/
│       ├── components/         # Overview, Digital Twin Center, Weekly Planning, AI Assistant/Agent Chat, etc.
│       └── App.jsx
│
├── docs/                       # AI agent design docs, ML architecture design
├── data/                       # migrated Digital Twin / employee dataset
├── docker-compose.yml          # DynamoDB Local + backend + n8n
└── .env.example
```

---

## Running the Project

### 1. Environment

```bash
cp .env.example .env    # fill in AWS + Ollama settings as needed
```

The AI Assistant/Agent expect a running Ollama daemon reachable at `OLLAMA_BASE_URL` (defaults to `http://localhost:11434`) with the configured model pulled locally, or an Ollama Cloud-enabled account for `OLLAMA_MODE=cloud`.

### 2. Infrastructure (DynamoDB Local, backend, n8n)

```bash
docker compose up -d
```

This starts DynamoDB Local, the Flask backend container, and n8n (for branch-specialist agent routing and automation webhooks).

### 3. Backend (native, for local development)

```bash
cd backend
pip install -r requirements-dev.txt   # add requirements-agent.txt for the AI Agent, requirements-ml.txt for the ML pipeline
python scripts/create_tables.py
python app.py
```

### 4. Frontend

```bash
cd frontend
npm install
npm run dev
```

---

## Testing

```bash
# Backend
cd backend
pytest

# Frontend
cd frontend
npm test
```

---

## Documentation

Deeper design docs live in [`docs/`](docs/):

- `ai_agent_technical_design.md` — LangGraph agent architecture
- `ai_agent_implementation_plan.md` — agent build plan
- `architecture_extension_ai_agent_governance.md` — guardrails/governance design
- `step14a_ml_architecture_design.md` — ML pipeline architecture

---

## Future Integration Points

- **n8n branch-specialist routing** — wired end-to-end (`AgentChat.jsx` → `n8n_eilat_agent_client.py` → shared n8n "agent-router" workflow), but disabled by default until a webhook URL is configured (`N8N_EILAT_AGENT_ENABLED`).
- **ML in production** — the trained baseline model outperforms the deterministic formula in backtesting (see `docs/`) but remains in shadow mode only; it does not influence any live recommendation yet.
- **Authentication/authorization** — no real identity system exists yet; all AI Agent activity is attributed to a single hardcoded MVP operator, with authorization guardrails in place ready for real identity to be wired in.

---

## Author

**Aviv Malul**

B.Sc. Computer Science
Software Developer | AI & Cloud Enthusiast
