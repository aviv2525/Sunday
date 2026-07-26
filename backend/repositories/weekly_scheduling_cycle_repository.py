from datetime import datetime, timezone

from botocore.exceptions import ClientError

from repositories._dynamo_helpers import build_set_update
from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


class WeeklySchedulingCycleRepository:
    """One item per weekly scheduling run (Step 12): links a CONFIRMED
    ShiftSubmissionBatches batch + branch to the set of complete weekly
    schedule alternatives generated from it. status starts "generated" and
    becomes "schedule_selected" once a manager selects one alternative
    (see WeeklyScheduleRecommendationRepository.select).
    """

    TABLE_NAME = "WeeklySchedulingCycles"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def get(self, scheduling_cycle_id):
        response = self._table.get_item(Key={"scheduling_cycle_id": scheduling_cycle_id})
        item = response.get("Item")
        return from_dynamo(item) if item else None

    def create(self, cycle_record):
        item = dict(cycle_record)
        item.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        item.setdefault("status", "generated")

        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(scheduling_cycle_id)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"Scheduling cycle {item['scheduling_cycle_id']} already exists"
                ) from exc
            raise

        return from_dynamo(item)

    def update(self, scheduling_cycle_id, fields):
        update_expression, names, values = build_set_update(dict(fields))

        try:
            response = self._table.update_item(
                Key={"scheduling_cycle_id": scheduling_cycle_id},
                UpdateExpression=update_expression,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ConditionExpression="attribute_exists(scheduling_cycle_id)",
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemNotFoundError(
                    f"Scheduling cycle {scheduling_cycle_id} does not exist"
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

        cycles = [from_dynamo(item) for item in items]
        return sorted(cycles, key=lambda c: c.get("created_at", ""), reverse=True)
