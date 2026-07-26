from botocore.exceptions import ClientError

from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


class SequenceRepository:
    TABLE_NAME = "Sequences"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def initialize(self, sequence_name, initial_value):
        item = {"sequence_name": sequence_name, "current_value": initial_value}

        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(sequence_name)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"Sequence {sequence_name} is already initialized"
                ) from exc
            raise

        return from_dynamo(item)

    def get_current(self, sequence_name):
        response = self._table.get_item(Key={"sequence_name": sequence_name})
        item = response.get("Item")
        if not item:
            raise ItemNotFoundError(f"Sequence {sequence_name} has not been initialized")
        return from_dynamo(item)["current_value"]

    def get_next(self, sequence_name):
        """Atomically increment and return the new value. Safe under concurrency:
        DynamoDB's ADD operator on a numeric attribute is a server-side atomic
        increment, not a read-modify-write done by this process.
        """
        try:
            response = self._table.update_item(
                Key={"sequence_name": sequence_name},
                UpdateExpression="ADD current_value :inc",
                ExpressionAttributeValues={":inc": 1},
                ConditionExpression="attribute_exists(sequence_name)",
                ReturnValues="UPDATED_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemNotFoundError(
                    f"Sequence {sequence_name} has not been initialized"
                ) from exc
            raise

        return from_dynamo(response["Attributes"])["current_value"]

    def ensure_at_least(self, sequence_name, minimum_value):
        """Atomically ensure current_value >= minimum_value.

        Initializes the sequence if it doesn't exist yet. If it exists with a
        lower value, raises it to minimum_value. If it already exists with a
        value >= minimum_value, leaves it unchanged. Never decreases an
        existing value. Returns (current_value, action) where action is one
        of "initialized", "updated", or "unchanged".
        """
        try:
            self.initialize(sequence_name, minimum_value)
            return minimum_value, "initialized"
        except ItemAlreadyExistsError:
            pass

        try:
            response = self._table.update_item(
                Key={"sequence_name": sequence_name},
                UpdateExpression="SET current_value = :new_value",
                ConditionExpression="current_value < :new_value",
                ExpressionAttributeValues={":new_value": to_dynamo(minimum_value)},
                ReturnValues="UPDATED_NEW",
            )
            return from_dynamo(response["Attributes"])["current_value"], "updated"
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return self.get_current(sequence_name), "unchanged"
            raise
