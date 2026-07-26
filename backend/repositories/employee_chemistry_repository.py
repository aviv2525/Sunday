from botocore.exceptions import ClientError

from repositories._dynamo_helpers import build_set_update
from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


def pair_key(employee_a, employee_b):
    """Canonical, order-independent key for an employee pair."""
    lo, hi = sorted((int(employee_a), int(employee_b)))
    return f"{lo:06d}-{hi:06d}"


def context_key(branch_city, weekday):
    return f"{branch_city}#{weekday}"


class EmployeeChemistryRepository:
    """One item per (employee pair, branch_city, weekday): a persisted,
    incrementally-updated pairwise chemistry score. Replaces the ad-hoc
    on-the-fly computation over historical shifts.csv/sales.csv
    (tools/business_analysis_tools.calculate_employee_chemistry) -- this
    repository stores the raw cumulative totals (shifts_together,
    total_sales_ils, total_profit_ils, cash_issues) alongside the derived
    chemistry_score, so future completed weeks can add to the totals and
    recompute the score without ever re-reading the full historical data.
    """

    TABLE_NAME = "EmployeeChemistry"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def get(self, pair_key_value, context_key_value):
        response = self._table.get_item(
            Key={"pair_key": pair_key_value, "context_key": context_key_value}
        )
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
        return [from_dynamo(item) for item in items]

    def create(self, record):
        if "pair_key" not in record or "context_key" not in record:
            raise ValueError("record must include pair_key and context_key")

        item = dict(record)
        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(pair_key) AND attribute_not_exists(context_key)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"EmployeeChemistry record {item['pair_key']}/{item['context_key']} already exists"
                ) from exc
            raise

        return from_dynamo(item)

    def update(self, pair_key_value, context_key_value, fields):
        update_expression, names, values = build_set_update(fields)

        try:
            response = self._table.update_item(
                Key={"pair_key": pair_key_value, "context_key": context_key_value},
                UpdateExpression=update_expression,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ConditionExpression="attribute_exists(pair_key) AND attribute_exists(context_key)",
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemNotFoundError(
                    f"EmployeeChemistry record {pair_key_value}/{context_key_value} does not exist"
                ) from exc
            raise

        return from_dynamo(response["Attributes"])
