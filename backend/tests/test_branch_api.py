"""API test for GET /branches. Branch data comes from the autouse
seeded_branches fixture (see tests/conftest.py), which transparently
monkeypatches branch_service.BranchRepository -- app.py's route picks this
up automatically since it calls the same shared branch_service module.
"""
import app as app_module


def test_get_branches_returns_seeded_branches():
    app_module.app.testing = True
    client = app_module.app.test_client()

    res = client.get("/branches")

    assert res.status_code == 200
    branches = res.get_json()["branches"]
    assert {"branch_id": 1, "branch_city": "Tel Aviv"} in branches
    assert {"branch_id": 8, "branch_city": "Eilat"} in branches
    assert len(branches) == 8
