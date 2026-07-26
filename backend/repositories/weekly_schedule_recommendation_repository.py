from datetime import datetime, timezone

from botocore.exceptions import ClientError

from repositories._dynamo_helpers import build_set_update
from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError
from services.dynamo_client import get_dynamodb_resource
from utils.dynamo_serialization import from_dynamo, to_dynamo


class WeeklyScheduleRecommendationRepository:
    """One item per generated complete weekly schedule alternative (Step
    12). Each item embeds the full snapshot needed to reproduce/explain the
    schedule later (assigned employees' Digital Twin category scores at
    generation time) so historical schedules never change when a Digital
    Twin is later recalculated. status starts "candidate"; select() flips
    exactly one schedule per scheduling_cycle_id to "selected" and demotes
    any previously-selected schedule in that cycle back to "candidate" --
    there is no GSI on scheduling_cycle_id (consistent with this project's
    existing pattern of scan + filter in Python for small tables), so the
    demotion step scans list_all() itself.
    """

    TABLE_NAME = "WeeklyScheduleRecommendations"

    def __init__(self, table_name=None):
        self.table_name = table_name or self.TABLE_NAME
        self._table = get_dynamodb_resource().Table(self.table_name)

    def get(self, schedule_id):
        response = self._table.get_item(Key={"schedule_id": schedule_id})
        item = response.get("Item")
        return from_dynamo(item) if item else None

    def create(self, schedule_record):
        item = dict(schedule_record)
        item.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        item.setdefault("status", "candidate")

        try:
            self._table.put_item(
                Item=to_dynamo(item),
                ConditionExpression="attribute_not_exists(schedule_id)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"Schedule {item['schedule_id']} already exists"
                ) from exc
            raise

        return from_dynamo(item)

    def update(self, schedule_id, fields):
        update_expression, names, values = build_set_update(dict(fields))

        try:
            response = self._table.update_item(
                Key={"schedule_id": schedule_id},
                UpdateExpression=update_expression,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ConditionExpression="attribute_exists(schedule_id)",
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemNotFoundError(f"Schedule {schedule_id} does not exist") from exc
            raise

        return from_dynamo(response["Attributes"])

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

        schedules = [from_dynamo(item) for item in items]
        return sorted(schedules, key=lambda s: s.get("created_at", ""), reverse=True)

    def list_for_cycle(self, scheduling_cycle_id):
        return [s for s in self.list_all() if s.get("scheduling_cycle_id") == scheduling_cycle_id]

    def select(self, schedule_id, selected_by=None):
        """Select exactly one schedule for its scheduling cycle: demotes any
        other "selected" schedule in the same cycle back to "candidate",
        then marks this one "selected". Not a single atomic transaction
        (the cycle's schedule count is small and unbounded, so a
        TransactWriteItems call isn't a good fit) -- if the process crashes
        between the demotion and the promotion, the cycle would briefly have
        zero selected schedules, never two, which is the safe failure mode.
        """
        target = self.get(schedule_id)
        if target is None:
            raise ItemNotFoundError(f"Schedule {schedule_id} does not exist")

        scheduling_cycle_id = target["scheduling_cycle_id"]
        for schedule in self.list_for_cycle(scheduling_cycle_id):
            if schedule["schedule_id"] != schedule_id and schedule.get("status") == "selected":
                self.update(schedule["schedule_id"], {"status": "candidate"})

        now = datetime.now(timezone.utc).isoformat()
        return self.update(schedule_id, {
            "status": "selected",
            "selected_at": now,
            "selected_by": selected_by or "Manager",
        })
