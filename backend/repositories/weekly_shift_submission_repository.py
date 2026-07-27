from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from repositories.exceptions import ItemAlreadyExistsError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


def date_shift_key(batch_id, date_str, shift_type):
    """The range-key value stored in the "date_shift" attribute. Scoped by
    batch_id (not just date+shift_type) so that two different batches can
    each hold their own answer for the same employee/date/shift -- an older
    batch (e.g. a stale test upload) can no longer silently block a newer
    one from ever storing a fresh submission for that same slot, which is
    exactly what happened before this fix: a real Shift Requests file's
    answer for a given day was rejected as a "duplicate" purely because an
    unrelated, much older batch had already claimed that (employee, date,
    shift) combination, and the scheduler -- which filters strictly by
    batch_id -- never saw the real answer at all.

    The attribute name stays "date_shift" (not renamed) so the live table's
    existing KeySchema doesn't need to change -- DynamoDB key attributes are
    immutable once a table is created; only the string this app chooses to
    put in that attribute needed to change. Old rows written under the
    previous "{date}#{shift_type}" format keep working (they simply belong
    to whichever batch originally wrote them); only new writes use this
    batch-scoped format, so there's no data migration to run.
    """
    return f"{batch_id}#{date_str}#{shift_type}"


class WeeklyShiftSubmissionRepository:
    """One item per (batch_id, employee_id, date, shift_type): a
    manager-uploaded availability record for the upcoming week (Step 11).
    Replaces shift_requests.csv as the Recommendation Engine's availability
    source (see services/virtual_shift_service.py) -- only submissions
    belonging to a CONFIRMED batch (see ShiftSubmissionBatchRepository) are
    used for recommendations; confirmation status lives on the batch, not
    duplicated onto every row, so confirming is a single fast write.
    """

    TABLE_NAME = "WeeklyShiftSubmissions"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def exists(self, employee_id, batch_id, date_str, shift_type):
        response = self._table.get_item(
            Key={"employee_id": employee_id, "date_shift": date_shift_key(batch_id, date_str, shift_type)},
            ProjectionExpression="employee_id",
        )
        return "Item" in response

    def create(self, item):
        item = dict(item)
        item["date_shift"] = date_shift_key(item["batch_id"], item["date"], item["shift_type"])

        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(date_shift)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"Submission already exists for employee {item['employee_id']} in batch "
                    f"{item['batch_id']} on {item['date']} ({item['shift_type']})"
                ) from exc
            raise

        return from_dynamo(item)

    def get_for_employee(self, employee_id):
        items = []
        kwargs = {"KeyConditionExpression": Key("employee_id").eq(employee_id)}
        while True:
            response = self._table.query(**kwargs)
            items.extend(response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            kwargs["ExclusiveStartKey"] = last_key
        return [from_dynamo(item) for item in items]

    def delete_for_employee(self, employee_id):
        """Delete every submission row for one employee. Controlled
        data-integrity cleanup use only.
        """
        records = self.get_for_employee(employee_id)
        with self._table.batch_writer() as batch:
            for record in records:
                batch.delete_item(Key={"employee_id": employee_id, "date_shift": record["date_shift"]})
        return len(records)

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
        return [from_dynamo(item) for item in items]
