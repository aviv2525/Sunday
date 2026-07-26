import pytest

from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError


def _config(**overrides):
    base = {
        "categories": {"sales_readiness": 0.18, "customer_service": 0.16},
        "scoring_config_version": 1,
    }
    base.update(overrides)
    return base


def test_get_current_returns_none_when_absent(scoring_config_repo):
    assert scoring_config_repo.get_current() is None


def test_create_initial(scoring_config_repo):
    result = scoring_config_repo.create_initial(_config())

    assert result["config_key"] == "current"
    current = scoring_config_repo.get_current()
    assert current["scoring_config_version"] == 1
    assert current["categories"]["sales_readiness"] == pytest.approx(0.18)


def test_create_initial_does_not_overwrite_existing(scoring_config_repo):
    scoring_config_repo.create_initial(_config())

    with pytest.raises(ItemAlreadyExistsError):
        scoring_config_repo.create_initial(_config(scoring_config_version=2))

    assert scoring_config_repo.get_current()["scoring_config_version"] == 1


def test_update_current(scoring_config_repo):
    scoring_config_repo.create_initial(_config())

    updated = scoring_config_repo.update_current({"scoring_config_version": 2})

    assert updated["scoring_config_version"] == 2
    assert scoring_config_repo.get_current()["scoring_config_version"] == 2


def test_update_current_requires_existing_config(scoring_config_repo):
    with pytest.raises(ItemNotFoundError):
        scoring_config_repo.update_current({"scoring_config_version": 2})
