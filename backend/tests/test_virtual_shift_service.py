"""Tests for services/virtual_shift_service.py's shared scoring primitives
that remain after the single-shift recommender was retired. Focused here
on _chemistry_percentile_lookup, which now reads EmployeeChemistry
(DynamoDB) instead of recomputing from historical CSV data.
"""
from repositories.employee_chemistry_repository import context_key, pair_key
from services import virtual_shift_service as svc


def _seed(chemistry_repo, employee_a, employee_b, branch_city, weekday, chemistry_score):
    chemistry_repo.create({
        "pair_key": pair_key(employee_a, employee_b),
        "context_key": context_key(branch_city, weekday),
        "employee_a": min(employee_a, employee_b),
        "employee_b": max(employee_a, employee_b),
        "branch_city": branch_city,
        "weekday": weekday,
        "shifts_together": 5,
        "total_sales_ils": 1000.0,
        "total_profit_ils": 600.0,
        "cash_issues": 0,
        "chemistry_score": chemistry_score,
    })


def test_no_records_returns_empty_lookup(chemistry_repo):
    result = svc._chemistry_percentile_lookup("Tel Aviv", "Monday", chemistry_repo=chemistry_repo)
    assert result == {}


def test_only_matching_branch_and_weekday_included(chemistry_repo):
    _seed(chemistry_repo, 101, 104, "Tel Aviv", "Monday", chemistry_score=50.0)
    _seed(chemistry_repo, 101, 106, "Haifa", "Monday", chemistry_score=80.0)
    _seed(chemistry_repo, 101, 107, "Tel Aviv", "Tuesday", chemistry_score=90.0)

    result = svc._chemistry_percentile_lookup("Tel Aviv", "Monday", chemistry_repo=chemistry_repo)

    assert set(result.keys()) == {(101, 104)}


def test_percentile_rank_matches_pandas_semantics(chemistry_repo):
    _seed(chemistry_repo, 101, 104, "Tel Aviv", "Monday", chemistry_score=10.0)
    _seed(chemistry_repo, 101, 106, "Tel Aviv", "Monday", chemistry_score=20.0)
    _seed(chemistry_repo, 101, 107, "Tel Aviv", "Monday", chemistry_score=30.0)

    result = svc._chemistry_percentile_lookup("Tel Aviv", "Monday", chemistry_repo=chemistry_repo)

    assert result[(101, 104)] < result[(101, 106)] < result[(101, 107)]
    assert result[(101, 107)] == 100.0  # highest score -> 100th percentile


def test_pair_key_order_independent_in_lookup(chemistry_repo):
    _seed(chemistry_repo, 104, 101, "Tel Aviv", "Monday", chemistry_score=50.0)  # stored a>b intentionally reversed

    result = svc._chemistry_percentile_lookup("Tel Aviv", "Monday", chemistry_repo=chemistry_repo)

    assert (101, 104) in result
