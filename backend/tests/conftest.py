"""Shared fixtures for repository tests.

These tests run against dedicated Test*-prefixed DynamoDB tables so they never
touch the real Employees/QuestionnaireAnswers/DigitalTwins/ScoringConfig/
Sequences tables used for local development (see test_create_tables.py,
which legitimately exercises the real table names since it tests the table
creation script itself — everything under this conftest is isolated from it).
"""
import pytest

from scripts.create_tables import TABLE_DEFINITIONS
from services.dynamo_client import get_dynamodb_client

TEST_TABLE_PREFIX = "Test"


def _test_table_name(real_table_name):
    return TEST_TABLE_PREFIX + real_table_name


def _test_table_definitions():
    definitions = []
    for definition in TABLE_DEFINITIONS:
        test_definition = dict(definition)
        test_definition["TableName"] = _test_table_name(definition["TableName"])
        definitions.append(test_definition)
    return definitions


def _clear_table(table, key_attributes):
    response = table.scan()
    items = response.get("Items", [])
    if not items:
        return
    with table.batch_writer() as batch:
        for item in items:
            key = {attr: item[attr] for attr in key_attributes}
            batch.delete_item(Key=key)


@pytest.fixture(scope="session")
def dynamo_client():
    client = get_dynamodb_client()
    try:
        client.list_tables(Limit=1)
    except Exception as exc:
        pytest.skip(f"DynamoDB Local is not reachable: {exc}")
    return client


@pytest.fixture(scope="session", autouse=True)
def test_tables(dynamo_client):
    """Create the Test*-prefixed tables for the session; drop only the ones
    this fixture itself created. Never touches the real development tables.
    """
    existing = set(dynamo_client.list_tables().get("TableNames", []))

    created_here = []
    for definition in _test_table_definitions():
        table_name = definition["TableName"]
        if table_name in existing:
            continue
        dynamo_client.create_table(
            TableName=table_name,
            KeySchema=definition["KeySchema"],
            AttributeDefinitions=definition["AttributeDefinitions"],
            BillingMode="PAY_PER_REQUEST",
        )
        waiter = dynamo_client.get_waiter("table_exists")
        waiter.wait(TableName=table_name, WaiterConfig={"Delay": 1, "MaxAttempts": 30})
        created_here.append(table_name)

    yield

    for table_name in created_here:
        dynamo_client.delete_table(TableName=table_name)
        waiter = dynamo_client.get_waiter("table_not_exists")
        waiter.wait(TableName=table_name, WaiterConfig={"Delay": 1, "MaxAttempts": 30})


BRANCH_CITIES = {
    1: "Tel Aviv", 2: "Ramat Gan", 3: "Rishon LeZion", 4: "Jerusalem",
    5: "Haifa", 6: "Beer Sheva", 7: "Netanya", 8: "Eilat",
}


@pytest.fixture
def branch_repo(test_tables):
    from repositories.branch_repository import BranchRepository

    repo = BranchRepository(table_name=_test_table_name("Branches"))
    yield repo
    _clear_table(repo._table, ["branch_id"])


@pytest.fixture
def chemistry_repo(test_tables):
    from repositories.employee_chemistry_repository import EmployeeChemistryRepository

    repo = EmployeeChemistryRepository(table_name=_test_table_name("EmployeeChemistry"))
    yield repo
    _clear_table(repo._table, ["pair_key", "context_key"])


@pytest.fixture(autouse=True)
def isolated_chemistry_repo(chemistry_repo, monkeypatch):
    """Every consumer of _chemistry_percentile_lookup (weekly_scheduling_service,
    virtual_shift_simulation_service, ml/scoring_interface, cleanup script)
    calls it with no repo override, so it always constructs its own default
    EmployeeChemistryRepository() -- monkeypatched here at its one
    definition site (virtual_shift_service.EmployeeChemistryRepository),
    same pattern as seeded_branches, so every test transparently uses the
    isolated table instead of the real one. Starts empty (unlike branches,
    no history is a valid default -- _combo_chemistry already degrades
    gracefully to a neutral 50.0 for any unscored pair).
    """
    from services import virtual_shift_service
    monkeypatch.setattr(virtual_shift_service, "EmployeeChemistryRepository", lambda: chemistry_repo)


@pytest.fixture(autouse=True)
def seeded_branches(branch_repo, monkeypatch):
    """Every test gets the same 8 branches the old hardcoded BRANCHES dict
    provided, transparently, without each test file needing its own setup.
    branch_service.BranchRepository is monkeypatched at its single
    definition site, so every consumer (onboarding, scheduling, simulation,
    weekly-performance, ML scoring) picks up this isolated table.
    """
    for branch_id, city in BRANCH_CITIES.items():
        branch_repo.create({"branch_id": branch_id, "branch_city": city})
    from services import branch_service
    monkeypatch.setattr(branch_service, "BranchRepository", lambda: branch_repo)


@pytest.fixture
def employee_repo(test_tables):
    from repositories.employee_repository import EmployeeRepository

    repo = EmployeeRepository(table_name=_test_table_name("Employees"))
    yield repo
    _clear_table(repo._table, ["employee_id"])


@pytest.fixture
def questionnaire_repo(test_tables):
    from repositories.questionnaire_answers_repository import QuestionnaireAnswersRepository

    repo = QuestionnaireAnswersRepository(table_name=_test_table_name("QuestionnaireAnswers"))
    yield repo
    _clear_table(repo._table, ["employee_id", "question_id"])


@pytest.fixture
def digital_twin_repo(test_tables):
    from repositories.digital_twin_repository import DigitalTwinRepository

    repo = DigitalTwinRepository(table_name=_test_table_name("DigitalTwins"))
    yield repo
    _clear_table(repo._table, ["employee_id"])


@pytest.fixture
def scoring_config_repo(test_tables):
    from repositories.scoring_config_repository import ScoringConfigRepository

    repo = ScoringConfigRepository(table_name=_test_table_name("ScoringConfig"))
    yield repo
    _clear_table(repo._table, ["config_key"])


@pytest.fixture
def sequence_repo(test_tables):
    from repositories.sequence_repository import SequenceRepository

    repo = SequenceRepository(table_name=_test_table_name("Sequences"))
    yield repo
    _clear_table(repo._table, ["sequence_name"])


@pytest.fixture
def agent_session_repo(test_tables):
    from repositories.agent_session_repository import AgentSessionRepository

    repo = AgentSessionRepository(table_name=_test_table_name("AgentSessions"))
    yield repo
    _clear_table(repo._table, ["session_id"])


@pytest.fixture
def shift_performance_repo(test_tables):
    from repositories.shift_performance_repository import ShiftPerformanceRepository

    repo = ShiftPerformanceRepository(table_name=_test_table_name("ShiftPerformance"))
    yield repo
    _clear_table(repo._table, ["employee_id", "shift_id"])


@pytest.fixture
def import_batch_repo(test_tables):
    from repositories.import_batch_repository import ImportBatchRepository

    repo = ImportBatchRepository(table_name=_test_table_name("ImportBatches"))
    yield repo
    _clear_table(repo._table, ["batch_id"])


@pytest.fixture
def weekly_shift_submission_repo(test_tables):
    from repositories.weekly_shift_submission_repository import WeeklyShiftSubmissionRepository

    repo = WeeklyShiftSubmissionRepository(table_name=_test_table_name("WeeklyShiftSubmissions"))
    yield repo
    _clear_table(repo._table, ["employee_id", "date_shift"])


@pytest.fixture
def shift_submission_batch_repo(test_tables):
    from repositories.shift_submission_batch_repository import ShiftSubmissionBatchRepository

    repo = ShiftSubmissionBatchRepository(table_name=_test_table_name("ShiftSubmissionBatches"))
    yield repo
    _clear_table(repo._table, ["batch_id"])


@pytest.fixture
def weekly_scheduling_cycle_repo(test_tables):
    from repositories.weekly_scheduling_cycle_repository import WeeklySchedulingCycleRepository

    repo = WeeklySchedulingCycleRepository(table_name=_test_table_name("WeeklySchedulingCycles"))
    yield repo
    _clear_table(repo._table, ["scheduling_cycle_id"])


@pytest.fixture
def weekly_schedule_recommendation_repo(test_tables):
    from repositories.weekly_schedule_recommendation_repository import WeeklyScheduleRecommendationRepository

    repo = WeeklyScheduleRecommendationRepository(table_name=_test_table_name("WeeklyScheduleRecommendations"))
    yield repo
    _clear_table(repo._table, ["schedule_id"])


@pytest.fixture
def shift_simulation_repo(test_tables):
    from repositories.shift_simulation_repository import ShiftSimulationRepository

    repo = ShiftSimulationRepository(table_name=_test_table_name("ShiftSimulations"))
    yield repo
    _clear_table(repo._table, ["simulation_id"])
