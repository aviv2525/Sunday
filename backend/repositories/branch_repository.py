from botocore.exceptions import ClientError

from repositories.exceptions import ItemAlreadyExistsError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


class BranchRepository:
    TABLE_NAME = "Branches"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def get(self, branch_id):
        response = self._table.get_item(Key={"branch_id": branch_id})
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

        branches = [from_dynamo(item) for item in items]
        return sorted(branches, key=lambda b: b["branch_id"])

    def create(self, branch):
        if "branch_id" not in branch:
            raise ValueError("branch must include branch_id")

        item = dict(branch)

        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(branch_id)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"Branch {item['branch_id']} already exists"
                ) from exc
            raise

        return from_dynamo(item)
