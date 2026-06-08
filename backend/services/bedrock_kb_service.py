import os
import boto3
from dotenv import load_dotenv
from pathlib import Path


import boto3

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env")

session = boto3.Session()
credentials = session.get_credentials()

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
KNOWLEDGE_BASE_ID = os.getenv("KNOWLEDGE_BASE_ID")
BEDROCK_MODEL_ARN = os.getenv("BEDROCK_MODEL_ARN")

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env_file = BASE_DIR / ".env"

load_dotenv(env_file)
bedrock_agent_runtime = boto3.client(
    "bedrock-agent-runtime",
    region_name=AWS_REGION
)


def query_knowledge_base(question: str) -> str:
    if not KNOWLEDGE_BASE_ID:
        raise ValueError("KNOWLEDGE_BASE_ID is missing in .env")

    if not BEDROCK_MODEL_ARN:
        raise ValueError("BEDROCK_MODEL_ARN is missing in .env")

    response = bedrock_agent_runtime.retrieve_and_generate(
        input={
            "text": question
        },
        retrieveAndGenerateConfiguration={
            "type": "KNOWLEDGE_BASE",
            "knowledgeBaseConfiguration": {
                "knowledgeBaseId": KNOWLEDGE_BASE_ID,
                "modelArn": BEDROCK_MODEL_ARN,
                "retrievalConfiguration": {
                    "vectorSearchConfiguration": {
                        "numberOfResults": 5
                    }
                }
            }
        }
    )

    return response["output"]["text"]
