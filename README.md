# SalesInsight AI

## Overview

SalesInsight AI is an AI-powered retail business intelligence platform built with Amazon Bedrock, Flask, Docker, and Amazon EC2.

The system allows retail managers and business owners to upload operational business data, generate analytical insights, and ask natural-language questions about employee performance, branch profitability, scheduling recommendations, and business operations.

The application combines Amazon Bedrock Knowledge Bases with custom Pandas-based business analytics to provide intelligent recommendations and decision support.

---

## Key Features

### Branch Manager Features

* Upload weekly business data
* Employee scheduling recommendations
* Employee chemistry analysis
* Shift planning support
* Employee management

### Business Owner Features

* Promotion recommendations
* Branch performance analysis
* Branch improvement recommendations
* Employee transfer recommendations
* Profitability insights
* Natural language business queries

---

## Architecture

```text
CSV Business Data
        ↓
Pandas Analytics Engine
        ↓
Business Insight Documents
        ↓
Amazon S3
        ↓
Amazon Bedrock Knowledge Base
        ↓
Flask API (boto3)
        ↓
React Frontend
        ↓
Docker Container
        ↓
Amazon EC2
```

---

## Technologies Used

| Component            | Technology                    |
| -------------------- | ----------------------------- |
| Frontend             | React                         |
| Backend              | Flask                         |
| AI Platform          | Amazon Bedrock                |
| Foundation Model     | Claude Haiku 4.5              |
| Knowledge Base       | Amazon Bedrock Knowledge Base |
| Storage              | Amazon S3                     |
| Analytics            | Pandas                        |
| Cloud Infrastructure | Amazon EC2                    |
| Containerization     | Docker                        |
| AWS SDK              | boto3                         |

---

## Business Intelligence Pipeline

The system extends traditional Retrieval-Augmented Generation (RAG) by generating business insights from structured retail datasets.

### Promotion Recommendations

Identifies employees suitable for promotion based on:

* Sales contribution
* Profit contribution
* Shift performance
* Employee tenure

### Transfer Recommendations

Identifies:

* Underperforming branches
* Employees suitable for transfer
* Branches requiring operational improvements

### Scheduling Recommendations

Provides staffing recommendations based on:

* Historical shift performance
* Employee availability
* Employee collaboration patterns
* Cash reconciliation results

---

## Example Questions

### Promotion

* Who should be promoted to branch manager?
* Which employee has the strongest performance?

### Branch Analysis

* Which branch should be prioritized for improvement?
* Which branch is the least profitable?

### Scheduling

* Which employees should work together in Tel Aviv on Wednesday?
* Who should be scheduled next week?

---

## Deployment

The application is containerized using Docker and deployed on Amazon EC2.

Public URL used during testing:

http://98.81.207.74:5000

---

## AWS Services

* Amazon Bedrock
* Amazon Bedrock Knowledge Base
* Amazon S3
* Amazon EC2
* IAM
* boto3

---

## Project Structure

```text
backend/
├── app.py
├── services/
│   ├── bedrock_kb_service.py
│   └── s3_data_loader.py
├── tools/
│   ├── business_analysis_tools.py
│   └── csv_to_documents.py

frontend/
├── src/
├── public/

Dockerfile
docker-compose.yml
requirements.txt
```

---

## Future Improvements

* Dynamic scheduling recommendations per branch
* Automated weekly data synchronization
* Seller and manager dashboards
* Advanced branch forecasting
* Business KPI dashboards
* Multi-tenant retail support

---

## Author

Aviv Malul

Computer Science Student

Oz VeRuach – Amazon Bedrock Project
