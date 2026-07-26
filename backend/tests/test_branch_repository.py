import pytest

from repositories.exceptions import ItemAlreadyExistsError

# IDs 1-8 are pre-seeded by the autouse `seeded_branches` fixture (see
# conftest.py) -- these tests use IDs outside that range to avoid colliding
# with it.


def _branch(branch_id, **overrides):
    base = {"branch_id": branch_id, "branch_city": "Tel Aviv"}
    base.update(overrides)
    return base


def test_create_and_get(branch_repo):
    branch_repo.create(_branch(101))

    result = branch_repo.get(101)

    assert result["branch_id"] == 101
    assert result["branch_city"] == "Tel Aviv"


def test_get_missing_returns_none(branch_repo):
    assert branch_repo.get(9999) is None


def test_create_rejects_duplicate(branch_repo):
    branch_repo.create(_branch(102))

    with pytest.raises(ItemAlreadyExistsError):
        branch_repo.create(_branch(102))


def test_list_all_sorted_by_branch_id(branch_repo):
    branch_repo.create(_branch(105, branch_city="Haifa"))
    branch_repo.create(_branch(101, branch_city="Tel Aviv"))
    branch_repo.create(_branch(103, branch_city="Rishon LeZion"))

    branches = branch_repo.list_all()
    new_ids = [b["branch_id"] for b in branches if b["branch_id"] >= 100]

    assert new_ids == [101, 103, 105]
