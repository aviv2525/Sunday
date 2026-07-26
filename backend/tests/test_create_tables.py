import pytest

from services.dynamo_client import get_dynamodb_client
from scripts.create_tables import TABLE_DEFINITIONS, create_tables

# These tests exercise the table-creation script's logic against dedicated
# TestCreate*-prefixed tables. They must never touch the real Employees/
# QuestionnaireAnswers/DigitalTwins/ScoringConfig/Sequences tables used for
# local development and migration, and must never touch the repository
# layer's Test*-prefixed tables from tests/conftest.py either — hence the
# distinct "TestCreate" prefix.

TEST_PREFIX = "TestCreate"

TEST_TABLE_DEFINITIONS = [
    {**definition, "TableName": TEST_PREFIX + definition["TableName"]}
    for definition in TABLE_DEFINITIONS
]

EXPECTED_TABLE_NAMES = [definition["TableName"] for definition in TEST_TABLE_DEFINITIONS]

EXPECTED_KEY_SCHEMAS = {
    TEST_PREFIX + "Branches": [{"AttributeName": "branch_id", "KeyType": "HASH"}],
    TEST_PREFIX + "EmployeeChemistry": [
        {"AttributeName": "pair_key", "KeyType": "HASH"},
        {"AttributeName": "context_key", "KeyType": "RANGE"},
    ],
    TEST_PREFIX + "Employees": [{"AttributeName": "employee_id", "KeyType": "HASH"}],
    TEST_PREFIX + "QuestionnaireAnswers": [
        {"AttributeName": "employee_id", "KeyType": "HASH"},
        {"AttributeName": "question_id", "KeyType": "RANGE"},
    ],
    TEST_PREFIX + "DigitalTwins": [{"AttributeName": "employee_id", "KeyType": "HASH"}],
    TEST_PREFIX + "ScoringConfig": [{"AttributeName": "config_key", "KeyType": "HASH"}],
    TEST_PREFIX + "Sequences": [{"AttributeName": "sequence_name", "KeyType": "HASH"}],
    TEST_PREFIX + "ShiftPerformance": [
        {"AttributeName": "employee_id", "KeyType": "HASH"},
        {"AttributeName": "shift_id", "KeyType": "RANGE"},
    ],
    TEST_PREFIX + "ImportBatches": [{"AttributeName": "batch_id", "KeyType": "HASH"}],
    TEST_PREFIX + "WeeklyShiftSubmissions": [
        {"AttributeName": "employee_id", "KeyType": "HASH"},
        {"AttributeName": "date_shift", "KeyType": "RANGE"},
    ],
    TEST_PREFIX + "ShiftSubmissionBatches": [{"AttributeName": "batch_id", "KeyType": "HASH"}],
    TEST_PREFIX + "WeeklySchedulingCycles": [{"AttributeName": "scheduling_cycle_id", "KeyType": "HASH"}],
    TEST_PREFIX + "WeeklyScheduleRecommendations": [{"AttributeName": "schedule_id", "KeyType": "HASH"}],
    TEST_PREFIX + "ShiftSimulations": [{"AttributeName": "simulation_id", "KeyType": "HASH"}],
    TEST_PREFIX + "AgentSessions": [{"AttributeName": "session_id", "KeyType": "HASH"}],
}


def _delete_test_create_tables(client):
    existing = set(client.list_tables().get("TableNames", []))
    for name in EXPECTED_TABLE_NAMES:
        if name in existing:
            client.delete_table(TableName=name)
            waiter = client.get_waiter("table_not_exists")
            waiter.wait(TableName=name, WaiterConfig={"Delay": 1, "MaxAttempts": 30})


@pytest.fixture(scope="module")
def create_tables_client():
    client = get_dynamodb_client()
    try:
        client.list_tables(Limit=1)
    except Exception as exc:
        pytest.skip(f"DynamoDB Local is not reachable: {exc}")
    return client


@pytest.fixture
def clean_tables(create_tables_client):
    """Ensure none of the TestCreate*-prefixed tables exist before the test,
    and remove them after. Never touches the real development tables.
    """
    _delete_test_create_tables(create_tables_client)
    yield
    _delete_test_create_tables(create_tables_client)


def test_creates_all_tables_on_empty_instance(clean_tables):
    created, skipped, failed = create_tables(table_definitions=TEST_TABLE_DEFINITIONS)

    assert set(created) == set(EXPECTED_TABLE_NAMES)
    assert skipped == []
    assert failed == []


def test_rerunning_script_is_idempotent(clean_tables):
    first_created, _, first_failed = create_tables(table_definitions=TEST_TABLE_DEFINITIONS)
    assert set(first_created) == set(EXPECTED_TABLE_NAMES)
    assert first_failed == []

    second_created, second_skipped, second_failed = create_tables(
        table_definitions=TEST_TABLE_DEFINITIONS
    )

    assert second_created == []
    assert set(second_skipped) == set(EXPECTED_TABLE_NAMES)
    assert second_failed == []


def test_expected_key_schemas(clean_tables, create_tables_client):
    create_tables(table_definitions=TEST_TABLE_DEFINITIONS)

    for table_name, expected_key_schema in EXPECTED_KEY_SCHEMAS.items():
        description = create_tables_client.describe_table(TableName=table_name)["Table"]
        assert description["KeySchema"] == expected_key_schema


def test_expected_billing_mode(clean_tables, create_tables_client):
    create_tables(table_definitions=TEST_TABLE_DEFINITIONS)

    for table_name in EXPECTED_TABLE_NAMES:
        description = create_tables_client.describe_table(TableName=table_name)["Table"]
        assert description["BillingModeSummary"]["BillingMode"] == "PAY_PER_REQUEST"


def test_agent_sessions_ttl_enabled(clean_tables, create_tables_client):
    """AgentSessions is the first table using DynamoDB TTL (expires_at).
    DynamoDB Local accepts the update_time_to_live call but -- unlike real
    AWS -- never actually expires items; this only asserts the
    specification was recorded, not that expiry actually happens.
    """
    create_tables(table_definitions=TEST_TABLE_DEFINITIONS)

    description = create_tables_client.describe_time_to_live(
        TableName=TEST_PREFIX + "AgentSessions"
    )["TimeToLiveDescription"]
    assert description["AttributeName"] == "expires_at"
    assert description["TimeToLiveStatus"] in ("ENABLED", "ENABLING")
