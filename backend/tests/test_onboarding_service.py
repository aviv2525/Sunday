"""Tests for the onboarding service against isolated Test*-prefixed tables
(see tests/conftest.py). Never touches the real Employees/QuestionnaireAnswers/
DigitalTwins/ScoringConfig/Sequences tables.
"""
import pytest

from repositories.exceptions import ItemNotFoundError
from services import employee_onboarding_service as onboarding


VALID_START_PAYLOAD = {
    "full_name": "Demo Onboarding Employee",
    "gender": "Female",
    "age": 24,
    "role": "employee",
    "branch_id": 1,
    "branch_city": "Tel Aviv",
}


def _valid_answers():
    """One valid answer per question, taken directly from the catalog's
    first allowed option -- content doesn't matter for most tests, only
    validity does.
    """
    catalog = onboarding.load_catalog()
    return [
        {"question_id": q["question_id"], "answer": q["allowed_options"][0]}
        for q in catalog["questions"]
    ]


@pytest.fixture
def seq(sequence_repo):
    sequence_repo.initialize("employee_id", 5999)
    return sequence_repo


# ---------------------------------------------------------------------------
# Questionnaire catalog
# ---------------------------------------------------------------------------

def test_questionnaire_catalog_returns_26_questions():
    response = onboarding.get_questionnaire_catalog_response()
    total = sum(len(section["questions"]) for section in response["sections"])
    assert total == 26
    assert response["version"] == "1.0"


def test_questionnaire_catalog_groups_by_section():
    response = onboarding.get_questionnaire_catalog_response()
    names = [s["name"] for s in response["sections"]]
    assert names == sorted(set(names), key=names.index)  # no section repeated non-contiguously
    assert "Background & Experience" in names
    assert "Physical Activity" in names


# ---------------------------------------------------------------------------
# start_onboarding
# ---------------------------------------------------------------------------

def test_start_onboarding_allocates_employee_id_atomically(employee_repo, seq):
    result = onboarding.start_onboarding(VALID_START_PAYLOAD, employee_repo=employee_repo, sequence_repo=seq)
    assert result["employee_id"] == 6000
    assert result["onboarding_status"] == "pending_questionnaire"

    stored = employee_repo.get(6000)
    assert stored["status"] == "pending"
    assert stored["onboarding_status"] == "pending_questionnaire"
    assert stored["source"] == "onboarding"
    assert stored["full_name"] == "Demo Onboarding Employee"


def test_start_onboarding_allocates_sequential_ids(employee_repo, seq):
    first = onboarding.start_onboarding(VALID_START_PAYLOAD, employee_repo=employee_repo, sequence_repo=seq)
    second = onboarding.start_onboarding(VALID_START_PAYLOAD, employee_repo=employee_repo, sequence_repo=seq)
    assert second["employee_id"] == first["employee_id"] + 1


@pytest.mark.parametrize("overrides,expected_message_fragment", [
    ({"full_name": ""}, "full_name"),
    ({"full_name": "   "}, "full_name"),
    ({"age": "not-a-number"}, "age"),
    ({"age": 5}, "age"),
    ({"age": 200}, "age"),
    ({"role": "Astronaut"}, "role"),
    ({"branch_id": 999}, "branch_id"),
    ({"branch_id": "not-a-number"}, "branch_id"),
    ({"branch_id": 1, "branch_city": "Haifa"}, "branch_city"),
])
def test_start_onboarding_rejects_invalid_fields(employee_repo, seq, overrides, expected_message_fragment):
    payload = {**VALID_START_PAYLOAD, **overrides}
    with pytest.raises(onboarding.OnboardingValidationError) as exc_info:
        onboarding.start_onboarding(payload, employee_repo=employee_repo, sequence_repo=seq)
    assert any(expected_message_fragment in msg for msg in exc_info.value.errors)


def test_start_onboarding_derives_branch_city_when_omitted(employee_repo, seq):
    payload = {**VALID_START_PAYLOAD}
    del payload["branch_city"]
    result = onboarding.start_onboarding(payload, employee_repo=employee_repo, sequence_repo=seq)
    stored = employee_repo.get(result["employee_id"])
    assert stored["branch_city"] == "Tel Aviv"


# ---------------------------------------------------------------------------
# submit_questionnaire_answers -- validation
# ---------------------------------------------------------------------------

@pytest.fixture
def pending_employee(employee_repo, seq):
    result = onboarding.start_onboarding(VALID_START_PAYLOAD, employee_repo=employee_repo, sequence_repo=seq)
    return result["employee_id"]


def test_submit_requires_exactly_26_answers(employee_repo, pending_employee):
    with pytest.raises(onboarding.OnboardingValidationError) as exc_info:
        onboarding.submit_questionnaire_answers(
            pending_employee, _valid_answers()[:25], employee_repo=employee_repo,
        )
    assert any("26" in msg for msg in exc_info.value.errors)


def test_submit_rejects_duplicate_question_ids(employee_repo, pending_employee):
    answers = _valid_answers()[:25]
    answers.append(answers[0])  # duplicate Q01, still 26 entries total
    with pytest.raises(onboarding.OnboardingValidationError) as exc_info:
        onboarding.submit_questionnaire_answers(pending_employee, answers, employee_repo=employee_repo)
    assert any("duplicate" in msg for msg in exc_info.value.errors)


def test_submit_rejects_unknown_question_id(employee_repo, pending_employee):
    answers = _valid_answers()[:25]
    answers.append({"question_id": "Q99", "answer": "whatever"})
    with pytest.raises(onboarding.OnboardingValidationError) as exc_info:
        onboarding.submit_questionnaire_answers(pending_employee, answers, employee_repo=employee_repo)
    assert any("unknown question_id" in msg for msg in exc_info.value.errors)


def test_submit_rejects_invalid_option(employee_repo, pending_employee):
    answers = _valid_answers()
    answers[0] = {"question_id": "Q01", "answer": "Not a real option"}
    with pytest.raises(onboarding.OnboardingValidationError) as exc_info:
        onboarding.submit_questionnaire_answers(pending_employee, answers, employee_repo=employee_repo)
    assert any("not an allowed option" in msg for msg in exc_info.value.errors)


def test_submit_unknown_employee_raises_not_found(employee_repo):
    with pytest.raises(onboarding.OnboardingNotFoundError):
        onboarding.submit_questionnaire_answers(999999, _valid_answers(), employee_repo=employee_repo)


# ---------------------------------------------------------------------------
# submit_questionnaire_answers -- successful atomic persistence
# ---------------------------------------------------------------------------

def test_successful_submit_creates_26_answers_one_twin_and_activates_employee(
    employee_repo, questionnaire_repo, digital_twin_repo, scoring_config_repo, pending_employee,
):
    scoring_config_repo.create_initial({
        "categories": {
            "sales_readiness": 0.18, "customer_service": 0.16, "reliability": 0.18,
            "teamwork": 0.14, "initiative": 0.12, "availability": 0.10,
            "retention_intent": 0.07, "physical_readiness": 0.05,
        },
        "questionnaire_initial_weight": 0.35,
        "historical_performance_weight": 0.65,
        "confidence_rule": "min(0.95, 0.35 + completed_shifts / 120)",
        "version": "1.0",
    })

    result = onboarding.submit_questionnaire_answers(
        pending_employee,
        _valid_answers(),
        employee_repo=employee_repo,
        scoring_config_repo=scoring_config_repo,
        questionnaire_table_name=questionnaire_repo.table_name,
        digital_twins_table_name=digital_twin_repo.table_name,
    )

    assert result["answers_saved"] == 26
    assert result["employee"]["status"] == "active"
    assert result["employee"]["onboarding_status"] == "twin_generated"

    stored_answers = questionnaire_repo.get_answers(pending_employee)
    assert len(stored_answers) == 26

    stored_employee = employee_repo.get(pending_employee)
    assert stored_employee["status"] == "active"
    assert stored_employee["onboarding_status"] == "twin_generated"

    twin = digital_twin_repo.get(pending_employee)
    assert twin is not None
    assert twin["profile_confidence"] == 0.35
    assert twin["completed_shifts_total"] == 0
    assert twin["source"] == "onboarding_initial"
    assert twin["twin_version"] == 1

    required_categories = [
        "sales_readiness_score", "customer_service_score", "reliability_score",
        "teamwork_score", "initiative_score", "availability_score",
        "retention_intent_score", "physical_readiness_score",
    ]
    for field in required_categories:
        assert field in twin

    assert "overall_twin_score" in twin


def test_new_employee_confidence_is_exactly_035(
    employee_repo, questionnaire_repo, digital_twin_repo, scoring_config_repo, pending_employee,
):
    scoring_config_repo.create_initial({
        "categories": {c: 0.125 for c in [
            "sales_readiness", "customer_service", "reliability", "teamwork",
            "initiative", "availability", "retention_intent", "physical_readiness",
        ]},
    })

    onboarding.submit_questionnaire_answers(
        pending_employee, _valid_answers(),
        employee_repo=employee_repo, scoring_config_repo=scoring_config_repo,
        questionnaire_table_name=questionnaire_repo.table_name,
        digital_twins_table_name=digital_twin_repo.table_name,
    )

    twin = digital_twin_repo.get(pending_employee)
    assert twin["profile_confidence"] == 0.35


def test_overall_score_uses_scoring_config_weights(
    employee_repo, questionnaire_repo, digital_twin_repo, scoring_config_repo, pending_employee,
):
    # all weight on sales_readiness -> overall_twin_score must equal that category's score
    scoring_config_repo.create_initial({
        "categories": {
            "sales_readiness": 1.0, "customer_service": 0.0, "reliability": 0.0,
            "teamwork": 0.0, "initiative": 0.0, "availability": 0.0,
            "retention_intent": 0.0, "physical_readiness": 0.0,
        },
    })

    onboarding.submit_questionnaire_answers(
        pending_employee, _valid_answers(),
        employee_repo=employee_repo, scoring_config_repo=scoring_config_repo,
        questionnaire_table_name=questionnaire_repo.table_name,
        digital_twins_table_name=digital_twin_repo.table_name,
    )

    twin = digital_twin_repo.get(pending_employee)
    assert twin["overall_twin_score"] == twin["sales_readiness_score"]


def test_resubmission_is_rejected(
    employee_repo, questionnaire_repo, digital_twin_repo, scoring_config_repo, pending_employee,
):
    scoring_config_repo.create_initial({
        "categories": {c: 0.125 for c in [
            "sales_readiness", "customer_service", "reliability", "teamwork",
            "initiative", "availability", "retention_intent", "physical_readiness",
        ]},
    })

    kwargs = dict(
        employee_repo=employee_repo, scoring_config_repo=scoring_config_repo,
        questionnaire_table_name=questionnaire_repo.table_name,
        digital_twins_table_name=digital_twin_repo.table_name,
    )
    onboarding.submit_questionnaire_answers(pending_employee, _valid_answers(), **kwargs)

    with pytest.raises(onboarding.OnboardingConflictError):
        onboarding.submit_questionnaire_answers(pending_employee, _valid_answers(), **kwargs)


def test_failed_transaction_leaves_no_partial_answers_or_twin(
    employee_repo, questionnaire_repo, digital_twin_repo, scoring_config_repo, pending_employee,
):
    """Pre-insert a single conflicting answer so the transaction's condition
    check fails partway through -- proves the whole transaction rolls back,
    not just the one conflicting item.
    """
    scoring_config_repo.create_initial({
        "categories": {c: 0.125 for c in [
            "sales_readiness", "customer_service", "reliability", "teamwork",
            "initiative", "availability", "retention_intent", "physical_readiness",
        ]},
    })

    questionnaire_repo.put_answers(pending_employee, [{"question_id": "Q01", "answer": "pre-existing"}])

    with pytest.raises(onboarding.OnboardingConflictError):
        onboarding.submit_questionnaire_answers(
            pending_employee, _valid_answers(),
            employee_repo=employee_repo, scoring_config_repo=scoring_config_repo,
            questionnaire_table_name=questionnaire_repo.table_name,
            digital_twins_table_name=digital_twin_repo.table_name,
        )

    # the one pre-existing answer survives untouched, but none of the other
    # 25 from the failed submission were written
    remaining = questionnaire_repo.get_answers(pending_employee)
    assert len(remaining) == 1
    assert remaining[0]["answer"] == "pre-existing"

    assert digital_twin_repo.get(pending_employee) is None

    employee = employee_repo.get(pending_employee)
    assert employee["onboarding_status"] == "pending_questionnaire"
    assert employee["status"] == "pending"
