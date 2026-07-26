import pandas as pd
import pytest

from repositories.employee_chemistry_repository import context_key, pair_key
from services import employee_chemistry_service as svc


# ---------------------------------------------------------------------------
# _recompute_score
# ---------------------------------------------------------------------------

def test_recompute_score_matches_original_formula():
    # Same formula as tools.business_analysis_tools.calculate_employee_chemistry:
    # avg_sales*0.0005 + avg_profit*0.0007 + shifts_together*5 - cash_issues*10
    score = svc._recompute_score(shifts_together=2, total_sales_ils=2000.0, total_profit_ils=1200.0, cash_issues=1)
    avg_sales, avg_profit = 1000.0, 600.0
    expected = round(avg_sales * 0.0005 + avg_profit * 0.0007 + 2 * 5 - 1 * 10, 2)
    assert score == expected


# ---------------------------------------------------------------------------
# update_from_completed_week
# ---------------------------------------------------------------------------

def _row(employee_id, shift_id, branch_id=1, date="2026-07-27", sales=1000.0, profit=600.0, cash_issue=False):
    return {
        "employee_id": employee_id, "shift_id": shift_id, "branch_id": branch_id, "date": date,
        "shift_type": "Morning", "hours_worked": 8.0,
        "total_sales_ils": sales, "gross_profit_ils": profit, "cash_issue": cash_issue,
    }


BRANCH_CITIES = {1: "Tel Aviv"}


def test_creates_new_pair_from_shared_shift(chemistry_repo):
    records = [_row(101, shift_id=1), _row(104, shift_id=1)]

    result = svc.update_from_completed_week(records, BRANCH_CITIES, chemistry_repo=chemistry_repo)

    assert result["pairs_updated"] == 1
    record = chemistry_repo.get(pair_key(101, 104), context_key("Tel Aviv", "Monday"))
    assert record["shifts_together"] == 1
    assert record["total_sales_ils"] == 2000.0  # both employees' sales summed for the shift
    assert record["total_profit_ils"] == 1200.0


def test_solo_shift_creates_no_pair(chemistry_repo):
    records = [_row(101, shift_id=1)]

    result = svc.update_from_completed_week(records, BRANCH_CITIES, chemistry_repo=chemistry_repo)

    assert result["pairs_updated"] == 0
    assert chemistry_repo.list_all() == []


def test_second_week_increments_existing_totals(chemistry_repo):
    week1 = [_row(101, shift_id=1), _row(104, shift_id=1)]
    svc.update_from_completed_week(week1, BRANCH_CITIES, chemistry_repo=chemistry_repo)

    week2 = [_row(101, shift_id=2, date="2026-08-03"), _row(104, shift_id=2, date="2026-08-03")]
    svc.update_from_completed_week(week2, BRANCH_CITIES, chemistry_repo=chemistry_repo)

    record = chemistry_repo.get(pair_key(101, 104), context_key("Tel Aviv", "Monday"))
    assert record["shifts_together"] == 2
    assert record["total_sales_ils"] == 4000.0


def test_cash_issue_on_any_row_increments_pair_cash_issues(chemistry_repo):
    records = [_row(101, shift_id=1, cash_issue=False), _row(104, shift_id=1, cash_issue=True)]

    svc.update_from_completed_week(records, BRANCH_CITIES, chemistry_repo=chemistry_repo)

    record = chemistry_repo.get(pair_key(101, 104), context_key("Tel Aviv", "Monday"))
    assert record["cash_issues"] == 1


def test_three_way_shift_updates_all_three_pairs(chemistry_repo):
    records = [_row(101, shift_id=1), _row(104, shift_id=1), _row(106, shift_id=1)]

    result = svc.update_from_completed_week(records, BRANCH_CITIES, chemistry_repo=chemistry_repo)

    assert result["pairs_updated"] == 3
    for a, b in [(101, 104), (101, 106), (104, 106)]:
        assert chemistry_repo.get(pair_key(a, b), context_key("Tel Aviv", "Monday")) is not None


def test_unknown_branch_skipped(chemistry_repo):
    records = [_row(101, shift_id=1, branch_id=999), _row(104, shift_id=1, branch_id=999)]

    result = svc.update_from_completed_week(records, BRANCH_CITIES, chemistry_repo=chemistry_repo)

    assert result["pairs_updated"] == 0


# ---------------------------------------------------------------------------
# bootstrap_from_historical
# ---------------------------------------------------------------------------

@pytest.fixture
def synthetic_historical_frames(monkeypatch):
    employees = pd.DataFrame([
        {"employee_id": 101, "full_name": "Alice"},
        {"employee_id": 104, "full_name": "Bob"},
    ])
    shifts = pd.DataFrame([
        {"shift_id": 1, "employee_id": 101, "branch_id": 1, "branch_city": "Tel Aviv", "weekday": "Monday", "date": "2026-01-05", "shift_type": "Morning", "hours_worked": 8},
        {"shift_id": 1, "employee_id": 104, "branch_id": 1, "branch_city": "Tel Aviv", "weekday": "Monday", "date": "2026-01-05", "shift_type": "Morning", "hours_worked": 8},
    ])
    sales = pd.DataFrame([
        {"shift_id": 1, "employee_id": 101, "branch_id": 1, "total_sales_ils": 1000.0, "gross_profit_ils": 600.0},
        {"shift_id": 1, "employee_id": 104, "branch_id": 1, "total_sales_ils": 1000.0, "gross_profit_ils": 600.0},
    ])
    cash = pd.DataFrame([{"branch_id": 1, "date": "2026-01-05", "cash_issue": False}])

    monkeypatch.setattr(svc, "ensure_files_exist_locally", lambda *a, **k: None)
    monkeypatch.setattr(svc, "load_all_frames", lambda **k: {
        "employees": employees, "shifts": shifts, "sales": sales, "daily_branch_cash": cash,
    })


def test_bootstrap_persists_pairs_from_historical_data(chemistry_repo, synthetic_historical_frames):
    result = svc.bootstrap_from_historical(chemistry_repo=chemistry_repo)

    assert result["created"] == 1
    record = chemistry_repo.get(pair_key(101, 104), context_key("Tel Aviv", "Monday"))
    assert record["shifts_together"] == 1
    assert record["total_sales_ils"] == 2000.0


def test_bootstrap_is_idempotent(chemistry_repo, synthetic_historical_frames):
    svc.bootstrap_from_historical(chemistry_repo=chemistry_repo)
    result = svc.bootstrap_from_historical(chemistry_repo=chemistry_repo)

    assert result["created"] == 0
    assert result["updated"] == 1
