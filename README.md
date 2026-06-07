# SalesInsight AI

## Overview

SalesInsight AI is an AI-powered retail business intelligence platform built with Amazon Bedrock, Flask, React, AWS Lambda, Amazon S3, Pandas, Docker, and Amazon EC2.

The platform enables retail managers and business owners to analyze operational data, manage employees, generate business insights, and interact with company information using natural language.

Unlike traditional dashboards, SalesInsight AI allows users to ask business questions in plain English and receive answers grounded in real company data through Retrieval-Augmented Generation (RAG).

---

# Project Goal

This project was developed as part of the AI-Augmented Software Engineering Training program.

The goal is to demonstrate a complete end-to-end AI application that combines:

* Flask Web Application
* Amazon Bedrock Agent
* Retrieval-Augmented Generation (RAG)
* AWS Tools / Action Groups
* Python Data Processing (Pandas)
* Docker Deployment
* Cloud-Native AWS Services

The system helps managers make faster and more informed decisions without manually searching through spreadsheets and reports.

---

# Key Features

## AI Business Assistant

Users can ask natural language questions such as:

* Which employees work best together?
* Who should work on Wednesday in Tel Aviv?
* Which employees are promotion candidates?
* What is the most profitable branch?
* Which branch is underperforming?
* Was there any cash shortage this week?
* Show all employees in the Haifa branch.

---

## Employee Management

Employees can be added in two ways:

### Web Interface

Managers can add employees directly from the Employee Management page.

### Natural Language Commands

Example:

```text
Add a new employee named Daniel Cohen, male, age 24, role Sales Associate, to the Tel Aviv branch.
```

The Bedrock Agent automatically invokes the employee management Action Group.

---

## Automatic Knowledge Base Updates

When employee information changes:

1. Employee data is updated.
2. Business documents are regenerated.
3. Knowledge Base synchronization starts automatically.
4. New information becomes searchable through RAG.

No manual synchronization is required.

---

# System Architecture

```text
User
 │
 ▼
React Frontend
 │
 ▼
Flask API
 │
 ▼
Amazon Bedrock Agent
 │
 ├── Knowledge Base (RAG)
 │
 └── Action Groups
       │
       ├── Add Employee
       └── Knowledge Base Sync
```

---

# Employee Creation Flow

```text
User
 │
 ▼
React Form / Natural Language Command
 │
 ▼
Flask API
 │
 ▼
Bedrock Agent
 │
 ▼
Add Employee Action Group
 │
 ▼
Lambda #1
 │
 ▼
employees.csv updated
 │
 ▼
Business documents regenerated
 │
 ▼
Lambda #2
 │
 ▼
Knowledge Base Sync
 │
 ▼
Updated Knowledge Base
 │
 ▼
Employee becomes searchable
```

---

# Business Data Flow

## Stage 1 – Upload Business Data

Managers upload CSV files containing:

* Employees
* Branches
* Sales
* Shift Requests
* Inventory
* Daily Cash Reports
* Promotion Data
* Employee Chemistry Data

---

## Stage 2 – Data Processing

Python and Pandas process the uploaded business data.

The system:

* Cleans data
* Validates records
* Calculates business metrics
* Generates structured business documents

Example:

Raw CSV:

```csv
Yael Bar,88.4,24
```

Generated Business Document:

```text
Yael Bar is a Sales Associate in the Tel Aviv branch.
Performance score: 88.4.
Tenure: 24 months.
```

---

## Stage 3 – Knowledge Base Generation

Generated documents are stored in Amazon S3.

Amazon Bedrock Knowledge Base:

* Creates embeddings
* Builds vector indexes
* Enables semantic retrieval

This forms the RAG layer of the application.

---

## Stage 4 – User Question

Example:

```text
Who should work Wednesday in Tel Aviv?
```

---

## Stage 5 – Retrieval (RAG)

The Bedrock Knowledge Base retrieves only the most relevant business documents.

Examples:

* Employee availability
* Promotion recommendations
* Performance metrics
* Chemistry scores
* Branch performance reports

---

## Stage 6 – Agent Reasoning

The Bedrock Agent combines:

* User question
* Retrieved business documents
* Tool outputs
* Conversation context

The LLM then generates a business-focused natural language response.

---

# Important Design Decision

Business analytics are calculated before reaching the LLM.

Pandas is responsible for:

* Performance metrics
* Employee rankings
* Scheduling recommendations
* Promotion analysis
* Branch performance calculations

The LLM does not calculate these metrics.

Instead, it explains and summarizes information that already exists in the business data.

This approach significantly reduces hallucinations and improves reliability.

---

# AI Tools & Action Groups

## Business Analytics Tools

The system generates business insight documents from retail datasets using Pandas.

| Analysis               | Purpose                                |
| ---------------------- | -------------------------------------- |
| Promotion Analysis     | Promotion recommendations              |
| Schedule Analysis      | Employee chemistry and scheduling      |
| Branch Health Analysis | Profitability and performance insights |
| Employee Analysis      | Performance evaluation                 |
| Sales Analysis         | Revenue and operational trends         |

---

## Action Group: Add Employee

Creates employees using either:

* Natural language commands
* Employee Management UI

Example:

```text
Add a new employee named Daniel Cohen, age 24, Sales Associate in Tel Aviv.
```

---

## Action Group: Knowledge Base Sync

Automatically updates the Bedrock Knowledge Base whenever business data changes.

---

# Technologies Used

| Component            | Technology                    |
| -------------------- | ----------------------------- |
| Frontend             | React + Vite                  |
| Backend              | Flask                         |
| AI Platform          | Amazon Bedrock                |
| Foundation Model     | Claude                        |
| AI Agent             | Amazon Bedrock Agent          |
| Knowledge Base       | Amazon Bedrock Knowledge Base |
| Action Groups        | AWS Lambda                    |
| Data Processing      | Pandas                        |
| Storage              | Amazon S3                     |
| Cloud Infrastructure | Amazon EC2                    |
| Containerization     | Docker                        |
| AWS SDK              | boto3                         |
| Version Control      | GitHub                        |

---

# AWS Services Used

* Amazon Bedrock Agent
* Amazon Bedrock Knowledge Base
* AWS Lambda
* Amazon S3
* Amazon EC2
* IAM
* boto3

---

# Project Structure

```text
salesinsight-ai/
├── backend/
│   ├── app.py
│   ├── services/
│   │   ├── bedrock_agent_service.py
│   │   ├── s3_data_loader.py
│   │   └── csv_to_documents.py
│   │
│   └── tools/
│       └── business_analysis_tools.py
│
├── frontend/
│   └── src/
│       ├── components/
│       │   ├── AskSection.jsx
│       │   ├── EmployeeSection.jsx
│       │   └── UploadSection.jsx
│
├── Dockerfile
├── docker-compose.yml
├── README.md
└── .env.example
```

---

# Running the Project

## Backend

```bash
cd backend
pip install -r requirements.txt
python app.py
```

## Frontend

```bash
cd frontend
npm install
npm run dev
```

---

## Docker

```bash
docker build -t salesinsight-ai .
docker run -p 5000:5000 salesinsight-ai
```

---

# Demonstrated Course Requirements

✅ Flask Application

✅ Retrieval-Augmented Generation (RAG)

✅ Amazon Bedrock Agent

✅ Action Groups / Tool Usage

✅ AWS Lambda Integration

✅ Pandas Data Processing

✅ Docker

✅ GitHub Repository

✅ Cloud Deployment

✅ Live AI Demonstration

---

# Future Improvements

* Employee Update Action Group
* Employee Delete Action Group
* Multi-session Chat History
* KPI Dashboards
* Forecasting Models
* Real-Time Alerts
* Mobile Application

---

# Author

**Aviv Malul**

B.Sc. Computer Science

Software Developer | AI & Cloud Enthusiast

Oz VeRuach – Amazon Bedrock Project

