import os
import boto3
from dotenv import load_dotenv
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
DYNAMODB_ENDPOINT_URL = os.getenv("DYNAMODB_ENDPOINT_URL")

_dynamodb_resource = None


def get_dynamodb_resource():
    """Return the single shared boto3 DynamoDB resource for the app.

    When DYNAMODB_ENDPOINT_URL is set (DynamoDB Local), dummy credentials are
    supplied directly so local development never depends on real AWS credentials
    being configured. When it is unset, no credentials are passed and boto3's
    standard credential chain (env vars, shared config, IAM role, etc.) resolves
    them, exactly as the rest of this app's boto3 clients already do.
    """
    global _dynamodb_resource

    if _dynamodb_resource is None:
        if DYNAMODB_ENDPOINT_URL:
            _dynamodb_resource = boto3.resource(
                "dynamodb",
                region_name=AWS_REGION,
                endpoint_url=DYNAMODB_ENDPOINT_URL,
                aws_access_key_id="local",
                aws_secret_access_key="local",
            )
        else:
            _dynamodb_resource = boto3.resource(
                "dynamodb",
                region_name=AWS_REGION,
            )

    return _dynamodb_resource


def get_dynamodb_client():
    """Return the low-level boto3 DynamoDB client backing the shared resource."""
    return get_dynamodb_resource().meta.client
