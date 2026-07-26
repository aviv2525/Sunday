from datetime import datetime, timezone

from botocore.exceptions import ClientError

from repositories._dynamo_helpers import build_set_update
from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


class ShiftSimulationRepository:
    """One item per Virtual Shift Simulation run (Step 13). A run may sit in
    status "pending_confirmation" (parsed rows + availability conflicts
    stored, no metrics computed yet) until every conflict is approved or the
    run is cancelled -- see services/virtual_shift_simulation_service.py.

    Unlike every other CSV-ingestion feature in this project, simulations
    are NOT checksum-deduplicated: re-running the same schedule is expected
    and useful (e.g. after Digital Twins change), so every call creates a
    new simulation_id rather than rejecting a repeat as a duplicate.
    """

    TABLE_NAME = "ShiftSimulations"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def get(self, simulation_id):
        response = self._table.get_item(Key={"simulation_id": simulation_id})
        item = response.get("Item")
        return from_dynamo(item) if item else None

    def create(self, record):
        item = dict(record)
        item.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        item.setdefault("status", "completed")

        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(simulation_id)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"Simulation {item['simulation_id']} already exists"
                ) from exc
            raise

        return from_dynamo(item)

    def update(self, simulation_id, fields):
        update_expression, names, values = build_set_update(dict(fields))

        try:
            response = self._table.update_item(
                Key={"simulation_id": simulation_id},
                UpdateExpression=update_expression,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ConditionExpression="attribute_exists(simulation_id)",
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemNotFoundError(f"Simulation {simulation_id} does not exist") from exc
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

        simulations = [from_dynamo(item) for item in items]
        return sorted(simulations, key=lambda s: s.get("created_at", ""), reverse=True)

    def delete(self, simulation_id):
        """Hard delete. Controlled data-integrity cleanup use only."""
        self._table.delete_item(Key={"simulation_id": simulation_id})
