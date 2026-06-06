# React + Vite

This template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the ESLint configuration

If you are developing a production application, we recommend using TypeScript with type-aware lint rules enabled. Check out the [TS template](https://github.com/vitejs/vite/tree/main/packages/create-vite/template-react-ts) for information on how to integrate TypeScript and [`typescript-eslint`](https://typescript-eslint.io) in your project.


# SalesInsight AI — Topic-Based RAG Web App

## Topic

The chosen topic is business decision support for a fashion retail chain.

The application helps branch managers, regional managers, and executives ask questions about retail operations, employee scheduling, inventory, branch performance, and operational improvement.

## Project Goal

The goal is to demonstrate a full RAG flow using:

* Amazon Bedrock Knowledge Base
* Flask
* boto3
* Docker
* EC2 deployment

## Documents Used

The knowledge base contains documents about:

* Branch performance
* Employee scheduling
* Inventory redistribution
* Cash discrepancy handling
* Promotion criteria
* Retail KPIs
* Operational improvement guidelines

## How the App Works

The user enters a business question in the Flask web page.

The Flask backend sends the question to Amazon Bedrock Knowledge Base using boto3.

Bedrock retrieves relevant information from the uploaded documents and returns an answer.

The answer is displayed in the web application.

## Current Status

For the mid-submission, the project demonstrates:

* Documents uploaded to S3
* Bedrock Knowledge Base created
* Data source synced successfully
* Flask app connected to Bedrock
* User question answered through the web interface

## Final Deployment Plan

The app will be containerized with Docker and deployed to a public EC2 instance.

## Cleanup

After testing, the EC2 instance and temporary AWS resources will be deleted to avoid unnecessary costs.
