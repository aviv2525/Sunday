# Sunday

**AI Workforce Planning Platform**

## Overview

Sunday is an AI-assisted workforce planning platform for multi-branch retail chains, built with Flask, React, Amazon DynamoDB, Amazon Bedrock, Amazon S3, and Docker.

Every employee has a persistent **Digital Twin** — a scored profile that starts from a questionnaire and evolves as real operational data (completed shifts, sales, reliability) accumulates. Sunday uses these Twins to generate complete weekly work schedules, simulate their predicted business outcome before publishing them, and answer natural-language business questions grounded in real company data.

---

## Key Features

### Employee Lifecycle & Digital Twins

A manager creates an employee's profile; the employee completes a 26-question onboarding questionnaire, which generates their initial Digital Twin (8 scored categories: sales readiness, customer service, reliability, teamwork, initiative, availability, retention intent, physical readiness). As real weekly shift performance is imported, each Twin's operationally-observable categories blend from the questionnaire baseline toward observed performance — confidence grows with completed shifts, capped so the questionnaire origin is never fully erased.

### Weekly Workforce Planning

1. Managers upload employees' weekly shift availability, review it, and confirm it.
2. The **Planning Engine** deterministically generates 2–3 complete weekly schedule alternatives (Best Overall Balance / Highest Sales Potential / Lowest Operational Risk), using Digital Twin scores, historical branch/shift sales data, and employee chemistry.
3. The manager compares and selects one, then exports it as a `shifts.csv` — in the same format as the historical data, so it can be hand-edited and re-used.

### Virtual Shift Simulation

An independent simulator evaluates any weekly schedule — generated, hand-edited, or created from scratch — and predicts its business outcome: predicted sales, team performance, chemistry, staffing coverage, burnout/workload risk, and an overall score, each with a deterministic, explained formula. Validation catches unresolvable employee references with fuzzy name-matching suggestions, and separately flags availability conflicts for explicit manager approval.

### AI Business Assistant

Ask natural-language questions about your business data (branch performance, employee chemistry, promotion candidates, cash discrepancies) via an Amazon Bedrock Agent grounded in your real, uploaded operational data through Retrieval-Augmented Generation (RAG).

### Machine Learning Foundation (shadow mode)

A historical-data ML pipeline reconstructs point-in-time Digital Twin features (avoiding leakage from future operational data) and trains baseline models to predict shift-level sales and risk. A shadow-mode scoring interface runs ML predictions alongside the deterministic engine for comparison — it does not yet affect any live recommendation.

### Platform Operations

An operational dashboard (KPIs, recent activity, system status), a Digital Twin Center (card-based employee browsing), and dedicated Infrastructure Status, Cloud Sync, and Automation Center pages give visibility into the platform's real state — every indicator reflects live application state, never a simulated one.

---

## Important Design Decision

Every score, prediction, and recommendation in Sunday is produced by **deterministic, documented formulas** over real data — not an LLM. The Bedrock Agent is used only for natural-language explanation and retrieval, never for scoring or scheduling decisions. This keeps every number explainable and reproducible.

---

## Technologies Used

| Component | Technology |
|---|---|
| Frontend | React + Vite |
| Backend | Flask |
| Database | Amazon DynamoDB (DynamoDB Local for development) |
| AI Assistant | Amazon Bedrock Agent + Knowledge Base (RAG) |
| Data Processing | Pandas |
| Machine Learning | scikit-learn |
| Storage | Amazon S3 |
| Containerization | Docker / Docker Compose |
| AWS SDK | boto3 |

---

## Project Structure

```text
sunday/ (formerly salesinsight-ai)
├── backend/
│   ├── app.py
│   ├── services/            # business logic: Digital Twins, scheduling, simulation, ML, platform status
│   ├── repositories/        # one class per DynamoDB table
│   ├── ml/                  # historical dataset builder, training pipeline, shadow-mode scoring
│   ├── scripts/             # migration, cleanup, and pipeline runner scripts
│   ├── config/              # scoring rubrics, staffing requirements, scheduling constraints
│   └── tests/
│
├── frontend/
│   └── src/
│       ├── components/      # Overview, Digital Twin Center, Decision Center, Cloud Sync, Automation, etc.
│       └── App.jsx
│
├── data/                    # migrated Digital Twin / employee dataset
├── docker-compose.yml       # DynamoDB Local
└── .env.example
```

---

## Running the Project

### Infrastructure (DynamoDB Local)

```bash
docker compose up -d dynamodb-local
```

### Backend

```bash
cd backend
pip install -r requirements-dev.txt   # add requirements-ml.txt for the ML pipeline
python scripts/create_tables.py
python app.py
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

---

## Future Integration Points

- **n8n** — the Automation Center's webhook endpoint (`POST /automation/webhook`) is live and ready to receive workflow calls; no automation logic is wired up yet.
- **Ollama** — the AI Assistant preview page shows the intended conversational experience (schedule explanations, employee summaries, risk analysis); no local model is connected yet.
- **ML in production** — the trained baseline model outperforms the deterministic formula in backtesting (see `docs/`) but remains in shadow mode only.

---

## Author

**Aviv Malul**

B.Sc. Computer Science
Software Developer | AI & Cloud Enthusiast
