"""Operational state needed to resume an AI Agent conversation across a
worker restart -- NOT a trace/observability store (Langfuse owns traces,
prompts, tool-call detail, latency, cost) and NOT a second copy of business
data (Digital Twins / Employee Chemistry / Employees / Schedules are always
read fresh from their own repositories -- see agent/config.py and
docs/ai_agent_implementation_plan.md Phase 1 for the reasoning).

Every item carries expires_at (epoch seconds) as a DynamoDB TTL attribute --
the first table in this project to use TTL. Enabling TTL on the table
happens once, in scripts/create_tables.py, via update_time_to_live(); this
repository only ever sets the attribute's value.
"""
import time
from datetime import datetime, timezone

from botocore.exceptions import ClientError

from repositories._dynamo_helpers import build_set_update
from repositories.exceptions import ItemNotFoundError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo

DEFAULT_TTL_SECONDS = 60 * 60 * 24 * 3  # 3 days


class AgentSessionRepository:
    TABLE_NAME = "AgentSessions"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def get(self, session_id):
        response = self._table.get_item(Key={"session_id": session_id})
        item = response.get("Item")
        return from_dynamo(item) if item else None

    def create(self, session_id, user_id, branch_id=None, selected_week=None, ttl_seconds=DEFAULT_TTL_SECONDS):
        now = datetime.now(timezone.utc).isoformat()
        item = {
            "session_id": session_id,
            "user_id": user_id,
            "branch_id": branch_id,
            "selected_week": selected_week,
            "conversation_summary": "",
            "planning_context": {},
            "recent_tool_context": [],
            "created_at": now,
            "updated_at": now,
            "expires_at": int(time.time()) + ttl_seconds,
        }
        self._table.put_item(Item=to_dynamo(item))
        return item

    def get_or_create(self, session_id, user_id, branch_id=None, selected_week=None):
        existing = self.get(session_id)
        if existing is not None:
            return existing
        return self.create(session_id, user_id, branch_id=branch_id, selected_week=selected_week)

    def update(self, session_id, fields, ttl_seconds=DEFAULT_TTL_SECONDS):
        """Merges fields and slides expires_at forward -- an actively-used
        session should not expire mid-conversation.
        """
        fields = dict(fields)
        fields["updated_at"] = datetime.now(timezone.utc).isoformat()
        fields["expires_at"] = int(time.time()) + ttl_seconds

        update_expression, names, values = build_set_update(fields)
        try:
            response = self._table.update_item(
                Key={"session_id": session_id},
                UpdateExpression=update_expression,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ConditionExpression="attribute_exists(session_id)",
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemNotFoundError(f"Agent session {session_id} does not exist") from exc
            raise

        return from_dynamo(response["Attributes"])

    def delete(self, session_id):
        self._table.delete_item(Key={"session_id": session_id})
