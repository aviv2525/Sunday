"""Create the DynamoDB tables for the Digital Twin domain. Idempotent — safe to re-run.

Does not seed any data and does not run migration.

Usage:
    cd backend && python scripts/create_tables.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.dynamo_client import get_dynamodb_client  # noqa: E402


TABLE_DEFINITIONS = [
    {
        "TableName": "Branches",
        "KeySchema": [{"AttributeName": "branch_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "branch_id", "AttributeType": "N"},
        ],
    },
    {
        "TableName": "EmployeeChemistry",
        "KeySchema": [
            {"AttributeName": "pair_key", "KeyType": "HASH"},
            {"AttributeName": "context_key", "KeyType": "RANGE"},
        ],
        "AttributeDefinitions": [
            {"AttributeName": "pair_key", "AttributeType": "S"},
            {"AttributeName": "context_key", "AttributeType": "S"},
        ],
    },
    {
        "TableName": "Employees",
        "KeySchema": [{"AttributeName": "employee_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "employee_id", "AttributeType": "N"},
        ],
    },
    {
        "TableName": "QuestionnaireAnswers",
        "KeySchema": [
            {"AttributeName": "employee_id", "KeyType": "HASH"},
            {"AttributeName": "question_id", "KeyType": "RANGE"},
        ],
        "AttributeDefinitions": [
            {"AttributeName": "employee_id", "AttributeType": "N"},
            {"AttributeName": "question_id", "AttributeType": "S"},
        ],
    },
    {
        "TableName": "DigitalTwins",
        "KeySchema": [{"AttributeName": "employee_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "employee_id", "AttributeType": "N"},
        ],
    },
    {
        "TableName": "ScoringConfig",
        "KeySchema": [{"AttributeName": "config_key", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "config_key", "AttributeType": "S"},
        ],
    },
    {
        "TableName": "Sequences",
        "KeySchema": [{"AttributeName": "sequence_name", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "sequence_name", "AttributeType": "S"},
        ],
    },
    {
        "TableName": "ShiftPerformance",
        "KeySchema": [
            {"AttributeName": "employee_id", "KeyType": "HASH"},
            {"AttributeName": "shift_id", "KeyType": "RANGE"},
        ],
        "AttributeDefinitions": [
            {"AttributeName": "employee_id", "AttributeType": "N"},
            {"AttributeName": "shift_id", "AttributeType": "N"},
        ],
    },
    {
        "TableName": "ImportBatches",
        "KeySchema": [{"AttributeName": "batch_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "batch_id", "AttributeType": "S"},
        ],
    },
    {
        "TableName": "WeeklyShiftSubmissions",
        "KeySchema": [
            {"AttributeName": "employee_id", "KeyType": "HASH"},
            {"AttributeName": "date_shift", "KeyType": "RANGE"},
        ],
        "AttributeDefinitions": [
            {"AttributeName": "employee_id", "AttributeType": "N"},
            {"AttributeName": "date_shift", "AttributeType": "S"},
        ],
    },
    {
        "TableName": "ShiftSubmissionBatches",
        "KeySchema": [{"AttributeName": "batch_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "batch_id", "AttributeType": "S"},
        ],
    },
    {
        "TableName": "WeeklySchedulingCycles",
        "KeySchema": [{"AttributeName": "scheduling_cycle_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "scheduling_cycle_id", "AttributeType": "S"},
        ],
    },
    {
        "TableName": "WeeklyScheduleRecommendations",
        "KeySchema": [{"AttributeName": "schedule_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "schedule_id", "AttributeType": "S"},
        ],
    },
    {
        "TableName": "ShiftSimulations",
        "KeySchema": [{"AttributeName": "simulation_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "simulation_id", "AttributeType": "S"},
        ],
    },
    {
        "TableName": "AgentSessions",
        "KeySchema": [{"AttributeName": "session_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "session_id", "AttributeType": "S"},
        ],
        # First table in this project to use DynamoDB TTL -- expires_at is a
        # plain epoch-seconds attribute; enabling TTL on it is an idempotent,
        # additive call handled separately in create_tables() below (not
        # every table definition needs this, so it isn't a shared key).
        "TimeToLiveAttribute": "expires_at",
    },
]


def _list_existing_table_names(client):
    names = []
    kwargs = {}
    while True:
        response = client.list_tables(**kwargs)
        names.extend(response.get("TableNames", []))
        last = response.get("LastEvaluatedTableName")
        if not last:
            break
        kwargs["ExclusiveStartTableName"] = last
    return set(names)


def _wait_until_active(client, table_name):
    waiter = client.get_waiter("table_exists")
    waiter.wait(TableName=table_name, WaiterConfig={"Delay": 1, "MaxAttempts": 30})


def _enable_ttl(client, table_name, ttl_attribute):
    """Best-effort: DynamoDB Local accepts this call but never actually
    expires items (documented AWS Local behavior) -- real AWS DynamoDB does.
    Never fails table creation if this call itself errors.
    """
    try:
        client.update_time_to_live(
            TableName=table_name,
            TimeToLiveSpecification={"Enabled": True, "AttributeName": ttl_attribute},
        )
    except Exception:  # noqa: BLE001 -- TTL setup must never block table creation
        pass


def create_tables(table_definitions=None):
    """Create every table in table_definitions that doesn't already exist.

    Defaults to the real TABLE_DEFINITIONS. Tests pass a renamed/prefixed
    definitions list so they never touch the real development tables.

    Returns (created, skipped, failed) where created/skipped are lists of table
    names and failed is a list of (table_name, error_message) tuples.
    """
    definitions = table_definitions if table_definitions is not None else TABLE_DEFINITIONS

    client = get_dynamodb_client()
    existing_tables = _list_existing_table_names(client)

    created, skipped, failed = [], [], []

    for definition in definitions:
        table_name = definition["TableName"]

        if table_name in existing_tables:
            skipped.append(table_name)
            continue

        try:
            client.create_table(
                TableName=table_name,
                KeySchema=definition["KeySchema"],
                AttributeDefinitions=definition["AttributeDefinitions"],
                BillingMode="PAY_PER_REQUEST",
            )
            _wait_until_active(client, table_name)
            ttl_attribute = definition.get("TimeToLiveAttribute")
            if ttl_attribute:
                _enable_ttl(client, table_name, ttl_attribute)
            created.append(table_name)
        except Exception as exc:
            failed.append((table_name, str(exc)))

    return created, skipped, failed


def main():
    created, skipped, failed = create_tables()

    print("DynamoDB table initialization summary")
    print("=" * 50)
    print(f"Created ({len(created)}): {created}")
    print(f"Skipped, already existed ({len(skipped)}): {skipped}")
    print(f"Failed ({len(failed)}):")
    for table_name, error in failed:
        print(f"  - {table_name}: {error}")

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
