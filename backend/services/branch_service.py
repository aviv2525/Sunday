"""Branch domain service -- the single source of truth for branch data.

Replaces two things that used to exist in parallel: the legacy S3-CSV read
behind GET /branches, and a hardcoded BRANCHES = {1: "Tel Aviv", ...} dict
that lived in employee_onboarding_service.py and was imported by several
other services for branch_id validation/city lookup.
"""
from repositories.branch_repository import BranchRepository


def list_branches(branch_repo=None):
    branch_repo = branch_repo or BranchRepository()
    return branch_repo.list_all()


def get_branch_city_map(branch_repo=None):
    """Returns {branch_id: branch_city} -- a drop-in replacement for the old
    hardcoded BRANCHES dict, used the same way (`branch_id not in cities`,
    `cities[branch_id]`, `cities.get(branch_id, "")`).
    """
    branch_repo = branch_repo or BranchRepository()
    return {b["branch_id"]: b["branch_city"] for b in branch_repo.list_all()}
