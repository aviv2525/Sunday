from datetime import datetime, timezone

from botocore.exceptions import ClientError

from repositories.exceptions import ItemAlreadyExistsError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


class ImportBatchRepository:
    """One item per processed weekly-performance import file, keyed by the
    SHA-256 checksum of its raw bytes. Whole-file idempotency guard: an
    identical file re-uploaded is rejected before any row is touched.

    A batch record is written only after the whole import has been
    attempted (see services/weekly_performance_service.py) -- so a run
    that crashes partway through never registers a checksum, and can be
    safely retried.
    """

    TABLE_NAME = "ImportBatches"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def get(self, batch_id):
        response = self._table.get_item(Key={"batch_id": batch_id})
        item = response.get("Item")
        return from_dynamo(item) if item else None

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
        return sorted(batches, key=lambda b: b.get("processed_at", ""), reverse=True)

    def create(self, batch_record):
        item = dict(batch_record)
        item.setdefault("processed_at", datetime.now(timezone.utc).isoformat())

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
