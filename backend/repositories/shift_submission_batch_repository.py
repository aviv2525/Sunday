from datetime import datetime, timezone

from botocore.exceptions import ClientError

from repositories._dynamo_helpers import build_set_update
from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


class ShiftSubmissionBatchRepository:
    """One item per uploaded weekly shift-submission file (Step 11), keyed
    by the SHA-256 checksum of its raw bytes (same whole-file idempotency
    pattern as ImportBatchRepository, Step 8). Tracks review/confirmation
    status: "pending_review" immediately after upload, "confirmed" once a
    manager approves it. Only submissions belonging to a confirmed batch
    are used by the Recommendation Engine.
    """

    TABLE_NAME = "ShiftSubmissionBatches"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def get(self, batch_id):
        response = self._table.get_item(Key={"batch_id": batch_id})
        item = response.get("Item")
        return from_dynamo(item) if item else None

    def create(self, batch_record):
        item = dict(batch_record)
        item.setdefault("uploaded_at", datetime.now(timezone.utc).isoformat())
        item.setdefault("status", "pending_review")

        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(batch_id)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"Batch {item['batch_id']} has already been recorded"
                ) from exc
            raise

        return from_dynamo(item)

    def confirm(self, batch_id):
        """Flip status pending_review -> confirmed. Fast, single-item write
        -- submission rows are never bulk-updated; the recommendation
        engine cross-references confirmed batch_ids instead (see
        list_all()).
        """
        fields = {"status": "confirmed", "confirmed_at": datetime.now(timezone.utc).isoformat()}
        update_expression, names, values = build_set_update(fields)

        try:
            response = self._table.update_item(
                Key={"batch_id": batch_id},
                UpdateExpression=update_expression,
                ConditionExpression="attribute_exists(batch_id) AND #status_attr = :pending_status",
                ExpressionAttributeNames={**names, "#status_attr": "status"},
                ExpressionAttributeValues={**values, ":pending_status": "pending_review"},
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                existing = self.get(batch_id)
                if existing is None:
                    raise ItemNotFoundError(f"Batch {batch_id} does not exist") from exc
                raise ItemAlreadyExistsError(
                    f"Batch {batch_id} is not pending review (status={existing.get('status')!r})"
                ) from exc
            raise

        return from_dynamo(response["Attributes"])

    def list_all(self):
        items = []
        kwargs = {}
        while True:
            response = self._table.scan(**kwargs)
            items.extend(response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            kwargs["ExclusiveStartKey"] = last_key

        batches = [from_dynamo(item) for item in items]
        return sorted(batches, key=lambda b: b.get("uploaded_at", ""), reverse=True)
