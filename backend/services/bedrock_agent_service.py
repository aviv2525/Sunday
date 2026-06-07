import os
import boto3
from dotenv import load_dotenv
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env", override=True)

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
BEDROCK_AGENT_ID = os.getenv("BEDROCK_AGENT_ID")
BEDROCK_AGENT_ALIAS_ID = os.getenv("BEDROCK_AGENT_ALIAS_ID")

agent_client = boto3.client(
    "bedrock-agent-runtime",
    region_name=AWS_REGION
)


def query_agent(question: str) -> str:
    if not BEDROCK_AGENT_ID:
        raise ValueError("BEDROCK_AGENT_ID is missing in .env")

    if not BEDROCK_AGENT_ALIAS_ID:
        raise ValueError("BEDROCK_AGENT_ALIAS_ID is missing in .env")

    response = agent_client.invoke_agent(
        agentId=BEDROCK_AGENT_ID,
        agentAliasId=BEDROCK_AGENT_ALIAS_ID,
        sessionId="salesinsight-debug-v1",
        inputText=question,
        enableTrace=True
    )

    answer = ""

    for event in response["completion"]:
        print("AGENT EVENT:", event)

        if "chunk" in event:
            chunk = event["chunk"]
            answer += chunk["bytes"].decode("utf-8")

    return answer
