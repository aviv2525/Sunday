from services import branch_service

# IDs 1-8 are pre-seeded by the autouse `seeded_branches` fixture (see
# conftest.py) -- these tests use IDs outside that range to avoid colliding
# with it.


def test_get_branch_city_map_includes_created_branches(branch_repo):
    branch_repo.create({"branch_id": 101, "branch_city": "Some City"})
    branch_repo.create({"branch_id": 102, "branch_city": "Another City"})

    result = branch_service.get_branch_city_map(branch_repo)

    assert result[101] == "Some City"
    assert result[102] == "Another City"


def test_get_branch_city_map_reflects_seeded_defaults(branch_repo):
    result = branch_service.get_branch_city_map(branch_repo)

    assert result[1] == "Tel Aviv"
    assert result[8] == "Eilat"


def test_list_branches_returns_full_records(branch_repo):
    branch_repo.create({"branch_id": 101, "branch_city": "Some City", "region": "Center"})

    result = branch_service.list_branches(branch_repo)
    created = next(b for b in result if b["branch_id"] == 101)

    assert created == {"branch_id": 101, "branch_city": "Some City", "region": "Center"}
