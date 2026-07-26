"""Verify connectivity to DynamoDB (Local or AWS). Does not create any tables.

Usage:
    cd backend && python scripts/check_dynamo_connection.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.dynamo_client import (  # noqa: E402
    get_dynamodb_client,
    AWS_REGION,
    DYNAMODB_ENDPOINT_URL,
)


def main():
    target = DYNAMODB_ENDPOINT_URL or f"AWS DynamoDB ({AWS_REGION})"
    print(f"Connecting to DynamoDB at: {target}")

    try:
        client = get_dynamodb_client()
        response = client.list_tables()
        tables = response.get("TableNames", [])
        print("SUCCESS: connected to DynamoDB.")
        print(f"Existing tables ({len(tables)}): {tables}")
    except Exception as exc:
        print(f"FAILURE: could not connect to DynamoDB - {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
