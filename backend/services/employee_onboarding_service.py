"""Employee onboarding: questionnaire catalog delivery, employee creation,
and atomic questionnaire+twin+activation persistence.

Scoring/transaction logic lives here, not in Flask routes (backend/app.py
only translates between HTTP and this service). Direct boto3 access is
confined to _submit_transaction(), the one place a DynamoDB
TransactWriteItems call is required; everything else goes through the
repository layer.

Repositories are dependency-injected (default to the real tables) so tests
can point every call at isolated Test*-prefixed tables without touching the
real Employees/QuestionnaireAnswers/DigitalTwins/ScoringConfig/Sequences data.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from botocore.exceptions import ClientError

from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.employee_repository import EmployeeRepository
from repositories.questionnaire_answers_repository import QuestionnaireAnswersRepository
from repositories.scoring_config_repository import ScoringConfigRepository
from repositories.sequence_repository import SequenceRepository
from services import branch_service
from services.dynamo_client import get_dynamodb_client
from services.twin_scoring import (
    compute_category_scores,
    compute_confidence,
    compute_overall_score,
    load_rubric,
)
from utils.dynamo_serialization import from_dynamo, to_dynamo

CATALOG_PATH = Path(__file__).resolve().parents[1] / "config" / "questionnaire_catalog.json"

# The only 2 roles in the system, per the System Design Document. Legacy
# 6-value taxonomy (Branch Manager, Senior Sales Associate, Sales
# Associate, Cashier, Visual Merchandiser) has been fully retired --
# Branch Manager and Shift Manager both map to shift_manager, everything
# else maps to employee (see scripts/migrate_employee_roles.py).
ALLOWED_ROLES = [
    "shift_manager",
    "employee",
]

MIN_AGE = 16
MAX_AGE = 80

QUESTIONNAIRE_ANSWER_COUNT = 26

_catalog_cache = None


class OnboardingValidationError(Exception):
    """Request failed validation. Callers should respond 400."""

    def __init__(self, errors):
        self.errors = errors if isinstance(errors, list) else [errors]
        super().__init__("; ".join(self.errors))


class OnboardingNotFoundError(Exception):
    """Referenced employee does not exist. Callers should respond 404."""


class OnboardingConflictError(Exception):
    """Request conflicts with the employee's current onboarding state.
    Callers should respond 409.
    """


class OnboardingTransactionError(Exception):
    """The atomic persistence transaction failed. Callers should respond 503.
    No partial data was written -- DynamoDB TransactWriteItems is all-or-nothing.
    """


def load_catalog():
    global _catalog_cache
    if _catalog_cache is None:
        with open(CATALOG_PATH, encoding="utf-8") as f:
            _catalog_cache = json.load(f)
    return _catalog_cache


def get_questionnaire_catalog_response():
    """{"version": ..., "sections": [{"name": ..., "questions": [...]}]}
    grouped by section, preserving first-appearance order. Purely a
    reshaping of the static catalog file -- never derived from employee data.
    """
    catalog = load_catalog()

    sections = []
    sections_by_name = {}
    for question in catalog["questions"]:
        section_name = question["section"]
        if section_name not in sections_by_name:
            section = {"name": section_name, "questions": []}
            sections_by_name[section_name] = section
            sections.append(section)
        sections_by_name[section_name]["questions"].append({
            "question_id": question["question_id"],
            "question": question["question"],
            "answer_type": question["answer_type"],
            "allowed_options": question["allowed_options"],
        })

    return {"version": catalog["version"], "sections": sections}


# ---------------------------------------------------------------------------
# Start onboarding
# ---------------------------------------------------------------------------

def _normalize_str(value):
    return value.strip() if isinstance(value, str) else value


def _validate_start_payload(data):
    errors = []
    data = data or {}
    branch_cities = branch_service.get_branch_city_map()

    full_name = _normalize_str(data.get("full_name"))
    if not full_name:
        errors.append("full_name is required")

    gender = _normalize_str(data.get("gender"))
    if not gender:
        errors.append("gender is required")

    age = data.get("age")
    try:
        age = int(age)
        if not (MIN_AGE <= age <= MAX_AGE):
            errors.append(f"age must be between {MIN_AGE} and {MAX_AGE}")
    except (TypeError, ValueError):
        errors.append("age must be a valid integer")
        age = None

    role = _normalize_str(data.get("role"))
    if not role:
        errors.append("role is required")
    elif role not in ALLOWED_ROLES:
        errors.append(f"role must be one of {ALLOWED_ROLES}")

    branch_id = data.get("branch_id")
    try:
        branch_id = int(branch_id)
    except (TypeError, ValueError):
        errors.append("branch_id must be a valid integer")
        branch_id = None

    branch_city = _normalize_str(data.get("branch_city"))
    if branch_id is not None:
        if branch_id not in branch_cities:
            errors.append(f"branch_id {branch_id} does not exist")
        elif branch_city and branch_city != branch_cities[branch_id]:
            errors.append(
                f"branch_city {branch_city!r} does not match branch_id {branch_id} "
                f"({branch_cities[branch_id]!r})"
            )
        elif not branch_city:
            branch_city = branch_cities[branch_id]
    elif not branch_city:
        errors.append("branch_city is required")

    if errors:
        raise OnboardingValidationError(errors)

    return {
        "full_name": full_name,
        "gender": gender,
        "age": age,
        "role": role,
        "branch_id": branch_id,
        "branch_city": branch_city,
    }


def start_onboarding(data, employee_repo=None, sequence_repo=None):
    employee_repo = employee_repo or EmployeeRepository()
    sequence_repo = sequence_repo or SequenceRepository()

    fields = _validate_start_payload(data)

    employee_id = sequence_repo.get_next("employee_id")

    employee_repo.create({
        "employee_id": employee_id,
        "full_name": fields["full_name"],
        "gender": fields["gender"],
        "age": fields["age"],
        "role": fields["role"],
        "branch_id": fields["branch_id"],
        "branch_city": fields["branch_city"],
        "tenure_months": 0,
        "status": "pending",
        "onboarding_status": "pending_questionnaire",
        "source": "onboarding",
    })

    return {"employee_id": employee_id, "onboarding_status": "pending_questionnaire"}


# ---------------------------------------------------------------------------
# Submit questionnaire answers
# ---------------------------------------------------------------------------

def _validate_answers_payload(answers, catalog):
    errors = []

    if not isinstance(answers, list):
        raise OnboardingValidationError("answers must be a list")

    catalog_questions = {q["question_id"]: q for q in catalog["questions"]}

    seen_question_ids = []
    answers_by_question_id = {}

    for entry in answers:
        if not isinstance(entry, dict) or "question_id" not in entry or "answer" not in entry:
            errors.append(f"malformed answer entry: {entry!r}")
            continue

        question_id = entry["question_id"]
        answer = entry["answer"]
        seen_question_ids.append(question_id)

        if question_id not in catalog_questions:
            errors.append(f"unknown question_id: {question_id}")
            continue

        allowed_options = catalog_questions[question_id]["allowed_options"]
        if answer not in allowed_options:
            errors.append(f"{question_id}: {answer!r} is not an allowed option")
            continue

        answers_by_question_id[question_id] = answer

    if len(seen_question_ids) != QUESTIONNAIRE_ANSWER_COUNT:
        errors.append(
            f"exactly {QUESTIONNAIRE_ANSWER_COUNT} answers are required, got {len(seen_question_ids)}"
        )

    duplicate_ids = sorted({qid for qid in seen_question_ids if seen_question_ids.count(qid) > 1})
    if duplicate_ids:
        errors.append(f"duplicate question IDs: {duplicate_ids}")

    missing_ids = sorted(set(catalog_questions.keys()) - set(seen_question_ids))
    if missing_ids:
        errors.append(f"missing answers for question IDs: {missing_ids}")

    if errors:
        raise OnboardingValidationError(errors)

    return answers_by_question_id


def _submit_transaction(employee_id, answer_items, twin_item, employees_table, questionnaire_table, digital_twins_table):
    """The one place in this service that talks to boto3 directly, because
    atomicity across 3 tables requires a single TransactWriteItems call --
    not achievable through the per-table repository interfaces.
    """
    now = datetime.now(timezone.utc).isoformat()

    transact_items = []

    for item in answer_items:
        transact_items.append({
            "Put": {
                "TableName": questionnaire_table,
                "Item": to_dynamo(item),
                "ConditionExpression": "attribute_not_exists(question_id)",
            }
        })

    transact_items.append({
        "Put": {
            "TableName": digital_twins_table,
            "Item": to_dynamo(twin_item),
            "ConditionExpression": "attribute_not_exists(employee_id)",
        }
    })

    transact_items.append({
        "Update": {
            "TableName": employees_table,
            "Key": to_dynamo({"employee_id": employee_id}),
            "UpdateExpression": "SET onboarding_status = :new_status, #s = :active, updated_at = :now",
            "ConditionExpression": "attribute_exists(employee_id) AND onboarding_status = :pending_status",
            "ExpressionAttributeNames": {"#s": "status"},
            "ExpressionAttributeValues": to_dynamo({
                ":new_status": "twin_generated",
                ":active": "active",
                ":now": now,
                ":pending_status": "pending_questionnaire",
            }),
        }
    })

    client = get_dynamodb_client()
    try:
        client.transact_write_items(TransactItems=transact_items)
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "TransactionCanceledException":
            raise OnboardingConflictError(
                f"Could not persist onboarding for employee {employee_id}: "
                "answers, twin, or employee state already exist or changed "
                "concurrently. No partial data was written."
            ) from exc
        raise OnboardingTransactionError(str(exc)) from exc


def submit_questionnaire_answers(
    employee_id,
    answers,
    employee_repo=None,
    scoring_config_repo=None,
    questionnaire_table_name=None,
    digital_twins_table_name=None,
):
    employee_repo = employee_repo or EmployeeRepository()
    scoring_config_repo = scoring_config_repo or ScoringConfigRepository()
    questionnaire_table_name = questionnaire_table_name or QuestionnaireAnswersRepository.TABLE_NAME
    digital_twins_table_name = digital_twins_table_name or DigitalTwinRepository.TABLE_NAME

    employee = employee_repo.get(employee_id)
    if employee is None:
        raise OnboardingNotFoundError(f"Employee {employee_id} not found")

    if employee.get("onboarding_status") != "pending_questionnaire":
        raise OnboardingConflictError(
            f"Employee {employee_id} is not awaiting a questionnaire "
            f"(onboarding_status={employee.get('onboarding_status')!r})"
        )

    catalog = load_catalog()
    answers_by_question_id = _validate_answers_payload(answers, catalog)

    rubric = load_rubric()
    category_scores = compute_category_scores(answers_by_question_id, rubric)

    scoring_config = scoring_config_repo.get_current()
    if scoring_config is None:
        raise OnboardingTransactionError("No ScoringConfig is configured; cannot generate a Digital Twin")

    overall_score = compute_overall_score(category_scores, scoring_config)
    confidence = compute_confidence(0)

    now = datetime.now(timezone.utc).isoformat()
    today = datetime.now(timezone.utc).date().isoformat()

    twin_item = {"employee_id": employee_id}
    for category, score in category_scores.items():
        twin_item[f"{category}_score"] = score
    twin_item.update({
        "overall_twin_score": overall_score,
        "profile_confidence": confidence,
        "completed_shifts_total": 0,
        "source": "onboarding_initial",
        "twin_version": 1,
        "questionnaire_version": rubric["version"],
        "scoring_config_version": scoring_config.get("version"),
        "generated_at": now,
        "last_updated": today,
    })

    answer_items = [
        {
            "employee_id": employee_id,
            "question_id": question_id,
            "answer": answer,
            "answered_at": now,
            "data_source": "onboarding_wizard",
        }
        for question_id, answer in answers_by_question_id.items()
    ]

    _submit_transaction(
        employee_id=employee_id,
        answer_items=answer_items,
        twin_item=twin_item,
        employees_table=employee_repo.table_name,
        questionnaire_table=questionnaire_table_name,
        digital_twins_table=digital_twins_table_name,
    )

    updated_employee = employee_repo.get(employee_id)

    return {
        "employee": updated_employee,
        "digital_twin": from_dynamo(to_dynamo(twin_item)),
        "answers_saved": len(answer_items),
    }
