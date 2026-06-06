# SalesInsight AI

## Overview

SalesInsight AI is an AI-powered retail business intelligence platform built with Amazon Bedrock, Flask, React, Docker, Amazon S3, AWS Lambda, and Amazon EC2.

The platform enables retail managers and business owners to analyze operational data, generate business insights, manage employees, and interact with company data using natural language.

The system combines structured business analytics with Amazon Bedrock Agents, Knowledge Bases, and Action Groups to provide both decision support and real-time business operations.

---

## Key Features

### AI Business Assistant

* Natural language business queries
* Employee performance analysis
* Promotion recommendations
* Branch profitability analysis
* Scheduling recommendations
* Employee transfer recommendations

### Employee Management

* View employee records
* Add employees through the web interface
* Add employees through natural language commands
* Automatic synchronization with the Knowledge Base

### Cloud-Native Architecture

* Amazon Bedrock Agent
* Amazon Bedrock Knowledge Base
* AWS Lambda Action Groups
* Amazon S3 storage
* Dockerized deployment on Amazon EC2

---

## Architecture

```text
React Frontend
       ↓
Flask API
       ↓
Amazon Bedrock Agent
       ↓
Knowledge Base + Action Groups
       ↓
───────────────────────────────
Business Questions
       ↓
Knowledge Base Retrieval
       ↓
Business Insights
───────────────────────────────
Employee Actions
       ↓
Lambda #1 (Add Employee)
       ↓
Amazon S3
       ↓
Lambda #2 (Knowledge Base Sync)
       ↓
Bedrock Ingestion Job
       ↓
Updated Knowledge Base
```

---

## Technologies Used

| Component            | Technology                    |
| -------------------- | ----------------------------- |
| Frontend             | React (Vite)                  |
| Backend              | Flask                         |
| AI Platform          | Amazon Bedrock                |
| Foundation Model     | Claude Haiku 4.5              |
| AI Agent             | Amazon Bedrock Agent          |
| Knowledge Base       | Amazon Bedrock Knowledge Base |
| Action Groups        | AWS Lambda                    |
| Storage              | Amazon S3                     |
| Analytics            | Pandas                        |
| Cloud Infrastructure | Amazon EC2                    |
| Containerization     | Docker                        |
| AWS SDK              | boto3                         |

---

## AI Tools & Action Groups

### Analytics Tools

The system generates business insight documents from retail datasets using Pandas.

| Tool                   | Purpose                                |
| ---------------------- | -------------------------------------- |
| Promotion Analysis     | Promotion recommendations              |
| Transfer Analysis      | Employee transfer suggestions          |
| Schedule Analysis      | Employee chemistry and scheduling      |
| Branch Health Analysis | Profitability and performance insights |

### Action Group: Add Employee

The Bedrock Agent can create employees using natural language.

Example:

> Add a new employee named Daniel Cohen, male, age 24, role Sales Associate, to the Tel Aviv branch.

Process:

```text
Agent
↓
Action Group
↓
Lambda #1
↓
employees.csv updated
↓
employees.txt updated
↓
Lambda #2
↓
Knowledge Base Sync
```

The new employee becomes available in future Knowledge Base queries without requiring manual synchronization.

---

## Example Questions

### Business Analysis

* Which branch is underperforming?
* Which employees should be promoted?
* What is the most profitable branch?
* Which employees work best together?

### Employee Management

* Add a new employee named Daniel Cohen, age 24, Sales Associate in Tel Aviv.
* Show all employees in the Haifa branch.
* Who is Aviv Lais?

---

## Deployment

The application is containerized using Docker and deployed on Amazon EC2.

```bash
docker build -t salesinsight-ai .
docker run -p 5000:5000 salesinsight-ai
```

Production deployment is hosted on Amazon EC2 and integrated with Amazon Bedrock services.

---

## AWS Services Used

* Amazon Bedrock Agent
* Amazon Bedrock Knowledge Base
* AWS Lambda
* Amazon S3
* Amazon EC2
* IAM
* boto3

---

## Project Structure

```text
salesinsight-ai/
├── backend/
│   ├── app.py
│   ├── services/
│   │   ├── bedrock_agent_service.py
│   │   ├── s3_data_loader.py
│   │   └── csv_to_documents.py
│   └── tools/
│       └── business_analysis_tools.py
│
├── frontend/
│   └── src/
│       ├── components/
│       │   ├── AskSection.jsx
│       │   └── EmployeeSection.jsx
│
├── Dockerfile
├── docker-compose.yml
├── README.md
└── .env.example
```

---

## Future Improvements

* Employee deletion Action Group
* Employee update Action Group
* Automated KPI dashboards
* Branch forecasting models
* Real-time operational alerts
* Multi-store support

---

## Author

Aviv Malul

Software Developer | AI & Cloud Enthusiast

Oz VeRuach – Amazon Bedrock Project
