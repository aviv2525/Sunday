from datetime import datetime, timezone

from botocore.exceptions import ClientError

from repositories._dynamo_helpers import build_set_update
from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo

CONFIG_KEY = "current"


class ScoringConfigRepository:
    TABLE_NAME = "ScoringConfig"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def get_current(self):
        response = self._table.get_item(Key={"config_key": CONFIG_KEY})
        item = response.get("Item")
        return from_dynamo(item) if item else None

    def create_initial(self, config):
        item = dict(config)
        item["config_key"] = CONFIG_KEY
        item.setdefault("updated_at", datetime.now(timezone.utc).isoformat())

        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(config_key)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError("Scoring config already exists") from exc
            raise

        return from_dynamo(item)

    def update_current(self, config):
        fields = dict(config)
        fields["updated_at"] = datetime.now(timezone.utc).isoformat()

        update_expression, names, values = build_set_update(fields)

        try:
            response = self._table.update_item(
                Key={"config_key": CONFIG_KEY},
                UpdateExpression=update_expression,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ConditionExpression="attribute_exists(config_key)",
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemNotFoundError("Scoring config does not exist yet") from exc
            raise

        return from_dynamo(response["Attributes"])
