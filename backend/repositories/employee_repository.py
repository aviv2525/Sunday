from datetime import datetime, timezone

from botocore.exceptions import ClientError

from repositories._dynamo_helpers import build_set_update
from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


class EmployeeRepository:
    TABLE_NAME = "Employees"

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

    def list_all(self, include_inactive=True):
        items = []
        kwargs = {}
        while True:
            response = self._table.scan(**kwargs)
            items.extend(response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            kwargs["ExclusiveStartKey"] = last_key

        employees = [from_dynamo(item) for item in items]
        if not include_inactive:
            employees = [e for e in employees if e.get("status") != "inactive"]
        return sorted(employees, key=lambda e: e["employee_id"])

    def create(self, employee):
        if "employee_id" not in employee:
            raise ValueError("employee must include employee_id")

        item = dict(employee)
        now = datetime.now(timezone.utc).isoformat()
        item.setdefault("created_at", now)
        item.setdefault("updated_at", now)

        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(employee_id)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"Employee {item['employee_id']} already exists"
                ) from exc
            raise

        return from_dynamo(item)

    def update(self, employee_id, fields):
        fields = dict(fields)
        fields["updated_at"] = datetime.now(timezone.utc).isoformat()

        update_expression, names, values = build_set_update(fields)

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
                raise ItemNotFoundError(f"Employee {employee_id} does not exist") from exc
            raise

        return from_dynamo(response["Attributes"])

    def soft_delete(self, employee_id):
        """Set status=inactive and updated_at. Never removes the item."""
        return self.update(employee_id, {"status": "inactive"})

    def delete(self, employee_id):
        """Hard delete. Controlled data-integrity cleanup use only (e.g.
        scripts/cleanup_duplicate_employees.py) -- normal employee removal
        should use soft_delete, never this.
        """
        self._table.delete_item(Key={"employee_id": employee_id})

    def update_onboarding_status(self, employee_id, onboarding_status):
        return self.update(employee_id, {"onboarding_status": onboarding_status})
