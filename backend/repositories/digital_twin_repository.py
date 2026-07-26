from datetime import datetime, timezone

from botocore.exceptions import ClientError

from repositories._dynamo_helpers import build_set_update
from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


class DigitalTwinRepository:
    TABLE_NAME = "DigitalTwins"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def exists(self, employee_id):
        response = self._table.get_item(
            Key={"employee_id": employee_id},
            ProjectionExpression="employee_id",
        )
        return "Item" in response

    def get(self, employee_id):
        response = self._table.get_item(Key={"employee_id": employee_id})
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
        return sorted([from_dynamo(item) for item in items], key=lambda t: t["employee_id"])

    def create(self, twin):
        if "employee_id" not in twin:
            raise ValueError("twin must include employee_id")

        item = dict(twin)
        now = datetime.now(timezone.utc).isoformat()
        item.setdefault("generated_at", now)
        item.setdefault("twin_version", 1)

        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(employee_id)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"Digital twin for employee {item['employee_id']} already exists"
                ) from exc
            raise

        return from_dynamo(item)

    def update(self, employee_id, fields):
        update_expression, names, values = build_set_update(dict(fields))

        try:
            response = self._table.update_item(
                Key={"employee_id": employee_id},
                UpdateExpression=update_expression,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ConditionExpression="attribute_exists(employee_id)",
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemNotFoundError(
                    f"Digital twin for employee {employee_id} does not exist"
                ) from exc
            raise

        return from_dynamo(response["Attributes"])

    def delete(self, employee_id):
        """Hard delete. Controlled data-integrity cleanup use only."""
        self._table.delete_item(Key={"employee_id": employee_id})
