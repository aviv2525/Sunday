from datetime import datetime, timezone

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from repositories.exceptions import ItemAlreadyExistsError
from services.dynamo_client import get_dynamodb_client, get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


class QuestionnaireAnswersRepository:
    TABLE_NAME = "QuestionnaireAnswers"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def get_answers(self, employee_id):
        items = []
        kwargs = {"KeyConditionExpression": Key("employee_id").eq(employee_id)}
        while True:
            response = self._table.query(**kwargs)
            items.extend(response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            kwargs["ExclusiveStartKey"] = last_key

        answers = [from_dynamo(item) for item in items]
        return sorted(answers, key=lambda answer: answer["question_id"])

    def put_answers(self, employee_id, answers):
        """Write answers for an employee that has none yet.

        Uses a single DynamoDB transaction so either all 26 answers are
        written or none are, and rejects the write entirely if any answer
        for this employee already exists (prevents silent double-submission).
        """
        if not answers:
            raise ValueError("answers must be a non-empty list")

        now = datetime.now(timezone.utc).isoformat()
        items = []
        for answer in answers:
            item = dict(answer)
            item["employee_id"] = employee_id
            item.setdefault("answered_at", now)
            items.append(to_dynamo(item))

        transact_items = [
            {
                "Put": {
                    "TableName": self.table_name,
                    "Item": item,
                    "ConditionExpression": "attribute_not_exists(question_id)",
                }
            }
            for item in items
        ]

        client = get_dynamodb_client()
        try:
            client.transact_write_items(TransactItems=transact_items)
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "TransactionCanceledException":
                raise ItemAlreadyExistsError(
                    f"Questionnaire answers already exist for employee {employee_id}"
                ) from exc
            raise

        return self.get_answers(employee_id)

    def replace_answers(self, employee_id, answers):
        """Unconditionally overwrite the answers for an employee."""
        if not answers:
            raise ValueError("answers must be a non-empty list")

        now = datetime.now(timezone.utc).isoformat()
        with self._table.batch_writer() as batch:
            for answer in answers:
                item = dict(answer)
                item["employee_id"] = employee_id
                item["answered_at"] = now
                batch.put_item(Item=to_dynamo(item))

        return self.get_answers(employee_id)

    def delete_answers(self, employee_id):
        """Delete all answers for an employee. Controlled rollback/testing use only."""
        answers = self.get_answers(employee_id)
        with self._table.batch_writer() as batch:
            for answer in answers:
                batch.delete_item(
                    Key={"employee_id": employee_id, "question_id": answer["question_id"]}
                )
