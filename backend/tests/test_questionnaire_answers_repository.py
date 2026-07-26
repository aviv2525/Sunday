import pytest

from repositories.exceptions import ItemAlreadyExistsError


def _answers(count=26):
    return [
        {"question_id": f"Q{i:02d}", "answer": f"Answer {i}"}
        for i in range(1, count + 1)
    ]


def test_put_and_get_answers_ordered_by_question_id(questionnaire_repo):
    questionnaire_repo.put_answers(9101, _answers())

    result = questionnaire_repo.get_answers(9101)

    assert len(result) == 26
    assert [a["question_id"] for a in result] == [f"Q{i:02d}" for i in range(1, 27)]


def test_put_answers_rejects_when_already_present(questionnaire_repo):
    questionnaire_repo.put_answers(9102, _answers())

    with pytest.raises(ItemAlreadyExistsError):
        questionnaire_repo.put_answers(9102, _answers())

    # rejected write must not have partially applied
    assert len(questionnaire_repo.get_answers(9102)) == 26


def test_replace_answers_overwrites_existing(questionnaire_repo):
    questionnaire_repo.put_answers(9103, _answers())

    replacement = _answers()
    replacement[0]["answer"] = "Updated answer"
    questionnaire_repo.replace_answers(9103, replacement)

    result = questionnaire_repo.get_answers(9103)
    assert len(result) == 26
    assert result[0]["answer"] == "Updated answer"


def test_delete_answers(questionnaire_repo):
    questionnaire_repo.put_answers(9104, _answers())

    questionnaire_repo.delete_answers(9104)

    assert questionnaire_repo.get_answers(9104) == []


def test_get_answers_for_unknown_employee_is_empty(questionnaire_repo):
    assert questionnaire_repo.get_answers(999999) == []
