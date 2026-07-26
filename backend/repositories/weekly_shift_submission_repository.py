from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from repositories.exceptions import ItemAlreadyExistsError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


def date_shift_key(date_str, shift_type):
    return f"{date_str}#{shift_type}"


class WeeklyShiftSubmissionRepository:
    """One item per (employee_id, date, shift_type): a manager-uploaded
    availability record for the upcoming week (Step 11). Replaces
    shift_requests.csv as the Recommendation Engine's availability source
    (see services/virtual_shift_service.py) -- only submissions belonging
    to a CONFIRMED batch (see ShiftSubmissionBatchRepository) are used for
    recommendations; confirmation status lives on the batch, not
    duplicated onto every row, so confirming is a single fast write.
    """

    TABLE_NAME = "WeeklyShiftSubmissions"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def exists(self, employee_id, date_str, shift_type):
        response = self._table.get_item(
            Key={"employee_id": employee_id, "date_shift": date_shift_key(date_str, shift_type)},
            ProjectionExpression="employee_id",
        )
        return "Item" in response

    def create(self, item):
        item = dict(item)
        item["date_shift"] = date_shift_key(item["date"], item["shift_type"])

        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(date_shift)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"Submission already exists for employee {item['employee_id']} on "
                    f"{item['date']} ({item['shift_type']})"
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
