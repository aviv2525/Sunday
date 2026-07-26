from boto3.dynamodb.conditions import Key

from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


class ShiftPerformanceRepository:
    """One item per (employee_id, shift_id): an employee's actual completed
    performance on one shift, imported from a weekly completed-shift file.

    Writes happen only through the weekly-performance service's atomic
    per-employee transaction (see services/weekly_performance_service.py),
    not through this repository directly, since each write must be
    coupled with a Digital Twin recalculation in the same transaction.
    This repository provides the read/existence-check side.
    """

    TABLE_NAME = "ShiftPerformance"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def exists(self, employee_id, shift_id):
        response = self._table.get_item(
            Key={"employee_id": employee_id, "shift_id": shift_id},
            ProjectionExpression="employee_id",
        )
        return "Item" in response

    def get_for_employee(self, employee_id):
        """All historical completed-shift performance records for one
        employee, across every import batch ever processed for them.
        """
        items = []
        kwargs = {"KeyConditionExpression": Key("employee_id").eq(employee_id)}
        while True:
            response = self._table.query(**kwargs)
            items.extend(response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            kwargs["ExclusiveStartKey"] = last_key

        records = [from_dynamo(item) for item in items]
        return sorted(records, key=lambda r: r["shift_id"])

    def delete_for_employee(self, employee_id):
        """Delete every performance record for one employee. Controlled
        data-integrity cleanup use only.
        """
        records = self.get_for_employee(employee_id)
        with self._table.batch_writer() as batch:
            for record in records:
                batch.delete_item(Key={"employee_id": employee_id, "shift_id": record["shift_id"]})
        return len(records)
