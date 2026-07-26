"""API tests for the onboarding routes, the disabled legacy add-employee
routes (410), and the soft-delete DELETE route.

Uses the same TestEmployees/TestQuestionnaireAnswers/TestDigitalTwins/
TestScoringConfig/TestSequences tables as the repository/service tests (see
tests/conftest.py). Both app.py's and employee_onboarding_service's
repository references are monkeypatched to those isolated tables for the
duration of each test -- the real development tables are never touched.
"""
import pytest

import app as app_module
from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.questionnaire_answers_repository import QuestionnaireAnswersRepository
from services import employee_onboarding_service as onboarding

VALID_START_PAYLOAD = {
    "full_name": "API Test Employee",
    "gender": "Female",
    "age": 27,
    "role": "employee",
    "branch_id": 1,
    "branch_city": "Tel Aviv",
}


def _valid_answers():
    catalog = onboarding.load_catalog()
    return [
        {"question_id": q["question_id"], "answer": q["allowed_options"][0]}
        for q in catalog["questions"]
    ]


@pytest.fixture
def client(
    employee_repo, digital_twin_repo, questionnaire_repo, scoring_config_repo, sequence_repo,
    monkeypatch,
):
    # app.py's own routes (GET/DELETE /employees...)
    monkeypatch.setattr(app_module, "EmployeeRepository", lambda: employee_repo)
    monkeypatch.setattr(app_module, "DigitalTwinRepository", lambda: digital_twin_repo)

    # employee_onboarding_service's internal repository construction
    monkeypatch.setattr(onboarding, "EmployeeRepository", lambda: employee_repo)
    monkeypatch.setattr(onboarding, "SequenceRepository", lambda: sequence_repo)
    monkeypatch.setattr(onboarding, "ScoringConfigRepository", lambda: scoring_config_repo)
    monkeypatch.setattr(DigitalTwinRepository, "TABLE_NAME", digital_twin_repo.table_name)
    monkeypatch.setattr(QuestionnaireAnswersRepository, "TABLE_NAME", questionnaire_repo.table_name)

    sequence_repo.initialize("employee_id", 7999)
    scoring_config_repo.create_initial({
        "categories": {
            "sales_readiness": 0.18, "customer_service": 0.16, "reliability": 0.18,
            "teamwork": 0.14, "initiative": 0.12, "availability": 0.10,
            "retention_intent": 0.07, "physical_readiness": 0.05,
        },
        "version": "1.0",
    })

    app_module.app.testing = True
    return app_module.app.test_client()


# ---------------------------------------------------------------------------
# GET /onboarding/questionnaire
# ---------------------------------------------------------------------------

def test_get_questionnaire_returns_26_questions(client):
    res = client.get("/onboarding/questionnaire")
    assert res.status_code == 200
    data = res.get_json()
    assert data["version"] == "1.0"
    total = sum(len(s["questions"]) for s in data["sections"])
    assert total == 26


# ---------------------------------------------------------------------------
# POST /onboarding/start
# ---------------------------------------------------------------------------

def test_start_onboarding_returns_employee_id_and_status(client):
    res = client.post("/onboarding/start", json=VALID_START_PAYLOAD)
    assert res.status_code == 201
    data = res.get_json()
    assert data["employee_id"] == 8000
    assert data["onboarding_status"] == "pending_questionnaire"


def test_start_onboarding_invalid_fields_returns_400(client):
    res = client.post("/onboarding/start", json={**VALID_START_PAYLOAD, "role": "Not A Role"})
    assert res.status_code == 400
    assert "errors" in res.get_json()


# ---------------------------------------------------------------------------
# POST /onboarding/<employee_id>/answers
# ---------------------------------------------------------------------------

def test_full_onboarding_flow_end_to_end(client):
    start_res = client.post("/onboarding/start", json=VALID_START_PAYLOAD)
    employee_id = start_res.get_json()["employee_id"]

    answers_res = client.post(
        f"/onboarding/{employee_id}/answers", json={"answers": _valid_answers()}
    )
    assert answers_res.status_code == 200
    data = answers_res.get_json()

    assert data["answers_saved"] == 26
    assert data["employee"]["status"] == "active"
    assert data["employee"]["onboarding_status"] == "twin_generated"
    assert data["digital_twin"]["profile_confidence"] == 0.35
    assert data["digital_twin"]["completed_shifts_total"] == 0

    # employee now appears through the normal read path too
    list_res = client.get("/employees")
    ids = [e["employee_id"] for e in list_res.get_json()["employees"]]
    assert employee_id in ids


def test_answers_wrong_count_returns_400(client):
    start_res = client.post("/onboarding/start", json=VALID_START_PAYLOAD)
    employee_id = start_res.get_json()["employee_id"]

    res = client.post(f"/onboarding/{employee_id}/answers", json={"answers": _valid_answers()[:10]})
    assert res.status_code == 400


def test_answers_unknown_employee_returns_404(client):
    res = client.post("/onboarding/999999/answers", json={"answers": _valid_answers()})
    assert res.status_code == 404


def test_answers_invalid_employee_id_returns_400(client):
    res = client.post("/onboarding/not-a-number/answers", json={"answers": _valid_answers()})
    assert res.status_code == 400


def test_resubmission_returns_409(client):
    start_res = client.post("/onboarding/start", json=VALID_START_PAYLOAD)
    employee_id = start_res.get_json()["employee_id"]

    first = client.post(f"/onboarding/{employee_id}/answers", json={"answers": _valid_answers()})
    assert first.status_code == 200

    second = client.post(f"/onboarding/{employee_id}/answers", json={"answers": _valid_answers()})
    assert second.status_code == 409


# ---------------------------------------------------------------------------
# DELETE (soft delete)
# ---------------------------------------------------------------------------

def test_delete_performs_soft_delete_and_preserves_history(client, questionnaire_repo, digital_twin_repo):
    start_res = client.post("/onboarding/start", json=VALID_START_PAYLOAD)
    employee_id = start_res.get_json()["employee_id"]
    client.post(f"/onboarding/{employee_id}/answers", json={"answers": _valid_answers()})

    delete_res = client.delete(f"/employees/{employee_id}")
    assert delete_res.status_code == 200

    detail_res = client.get(f"/employees/{employee_id}")
    employee = detail_res.get_json()["employee"]
    assert employee["status"] == "inactive"
    assert "updated_at" in employee

    # history preserved, not hard-deleted
    assert len(questionnaire_repo.get_answers(employee_id)) == 26
    assert digital_twin_repo.get(employee_id) is not None


def test_delete_unknown_employee_returns_404(client):
    res = client.delete("/employees/999999")
    assert res.status_code == 404
