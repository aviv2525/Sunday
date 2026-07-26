import pytest

from repositories.exceptions import ItemAlreadyExistsError


def _twin(employee_id, **overrides):
    base = {
        "employee_id": employee_id,
        "overall_twin_score": 84.4,
        "profile_confidence": 0.95,
    }
    base.update(overrides)
    return base


def test_create_and_get(digital_twin_repo):
    digital_twin_repo.create(_twin(9201))

    result = digital_twin_repo.get(9201)

    assert result["employee_id"] == 9201
    assert result["overall_twin_score"] == pytest.approx(84.4)
    assert result["twin_version"] == 1
    assert "generated_at" in result


def test_create_rejects_duplicate(digital_twin_repo):
    digital_twin_repo.create(_twin(9202))

    with pytest.raises(ItemAlreadyExistsError):
        digital_twin_repo.create(_twin(9202))


def test_update(digital_twin_repo):
    digital_twin_repo.create(_twin(9203))

    updated = digital_twin_repo.update(9203, {"overall_twin_score": 90.1, "twin_version": 2})

    assert updated["overall_twin_score"] == pytest.approx(90.1)
    assert updated["twin_version"] == 2
    assert digital_twin_repo.get(9203)["twin_version"] == 2


def test_list_all(digital_twin_repo):
    digital_twin_repo.create(_twin(9204))
    digital_twin_repo.create(_twin(9205))

    twins = digital_twin_repo.list_all()

    ids = {t["employee_id"] for t in twins}
    assert {9204, 9205}.issubset(ids)


def test_exists(digital_twin_repo):
    assert digital_twin_repo.exists(9206) is False
    digital_twin_repo.create(_twin(9206))
    assert digital_twin_repo.exists(9206) is True


def test_decimal_round_trip_through_actual_write(digital_twin_repo):
    digital_twin_repo.create(
        _twin(9207, overall_twin_score=83.87, profile_confidence=0.353)
    )

    result = digital_twin_repo.get(9207)

    assert isinstance(result["overall_twin_score"], float)
    assert result["overall_twin_score"] == pytest.approx(83.87)
    assert isinstance(result["profile_confidence"], float)
    assert result["profile_confidence"] == pytest.approx(0.353)
    assert isinstance(result["employee_id"], int)
