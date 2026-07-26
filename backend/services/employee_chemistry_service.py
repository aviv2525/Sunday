"""Employee Chemistry: bootstrapped ONCE from historical data, then updated
incrementally per completed week. After the bootstrap, EmployeeChemistry is
a DynamoDB runtime entity -- the Planning Engine reads it directly (see
virtual_shift_service._chemistry_percentile_lookup) and the full historical
dataset is never re-read for chemistry again.

Both functions below reuse the exact pairwise formula already documented
in tools.business_analysis_tools.calculate_employee_chemistry /
pairwise_chemistry_from_dataframes -- this module only adds persistence
and incremental accumulation on top of it.
"""
from datetime import date
from itertools import combinations

from repositories.employee_chemistry_repository import (
    EmployeeChemistryRepository,
    context_key,
    pair_key,
)
from services.sunday_data_loader import (
    SUNDAY_DATA_LOCAL_DIR,
    ensure_files_exist_locally,
    load_all_frames,
)
from tools.business_analysis_tools import pairwise_chemistry_from_dataframes

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

BOOTSTRAP_SOURCE_FILES = ["employees.csv", "shifts.csv", "sales.csv", "daily_branch_cash.csv"]


def _load_historical_frames(data_dir=None):
    data_dir = data_dir or SUNDAY_DATA_LOCAL_DIR
    ensure_files_exist_locally(BOOTSTRAP_SOURCE_FILES, local_dir=data_dir)
    frames = load_all_frames(local_dir=data_dir)
    return frames["employees"], frames["shifts"], frames["sales"], frames["daily_branch_cash"]


def _upsert(chemistry_repo, record):
    existing = chemistry_repo.get(record["pair_key"], record["context_key"])
    if existing is None:
        chemistry_repo.create(record)
        return "created"
    fields = {k: v for k, v in record.items() if k not in ("pair_key", "context_key")}
    chemistry_repo.update(record["pair_key"], record["context_key"], fields)
    return "updated"


def bootstrap_from_historical(data_dir=None, chemistry_repo=None):
    """One-time bootstrap: computes pairwise chemistry for every
    (branch_city, weekday) combination present in the historical Sunday
    dataset (synced from S3) and persists the results. Safe to re-run --
    an existing pair+context record is overwritten with a freshly
    recomputed one, not duplicated or added to (this is the ONE-TIME full
    recompute; see update_from_completed_week for the ongoing incremental
    path used after this).
    """
    chemistry_repo = chemistry_repo or EmployeeChemistryRepository()
    employees, shifts, sales, cash = _load_historical_frames(data_dir)

    created, updated = 0, 0
    for branch_city in sorted(shifts["branch_city"].dropna().unique()):
        for weekday in WEEKDAYS:
            chemistry_df = pairwise_chemistry_from_dataframes(employees, shifts, sales, cash, branch_city, weekday)
            if chemistry_df.empty:
                continue

            for _, row in chemistry_df.iterrows():
                employee_a = int(min(row["employee_a"], row["employee_b"]))
                employee_b = int(max(row["employee_a"], row["employee_b"]))
                shifts_together = int(row["shifts_together"])
                record = {
                    "pair_key": pair_key(employee_a, employee_b),
                    "context_key": context_key(branch_city, weekday),
                    "employee_a": employee_a,
                    "employee_b": employee_b,
                    "branch_city": branch_city,
                    "weekday": weekday,
                    "shifts_together": shifts_together,
                    "total_sales_ils": round(row["avg_sales_together"] * shifts_together, 2),
                    "total_profit_ils": round(row["avg_profit_together"] * shifts_together, 2),
                    "cash_issues": int(row["cash_issues_together"]),
                    "chemistry_score": float(row["chemistry_score"]),
                }
                outcome = _upsert(chemistry_repo, record)
                if outcome == "created":
                    created += 1
                else:
                    updated += 1

    return {"created": created, "updated": updated}


def _recompute_score(shifts_together, total_sales_ils, total_profit_ils, cash_issues):
    """Exact same formula as calculate_employee_chemistry, applied to
    cumulative totals instead of one bootstrap pass's totals.
    """
    avg_sales = total_sales_ils / shifts_together
    avg_profit = total_profit_ils / shifts_together
    return round(avg_sales * 0.0005 + avg_profit * 0.0007 + shifts_together * 5 - cash_issues * 10, 2)


def update_from_completed_week(valid_records, branch_cities, chemistry_repo=None):
    """Incremental update, called once per weekly-performance import (see
    weekly_performance_service.import_weekly_performance) with the SAME
    valid_records list already validated there. Groups by shift_id to find
    coworkers, and for every pair sharing a shift, adds this shift's
    contribution to their existing cumulative totals -- never re-reads the
    historical dataset.
    """
    chemistry_repo = chemistry_repo or EmployeeChemistryRepository()

    by_shift = {}
    for record in valid_records:
        by_shift.setdefault(record["shift_id"], []).append(record)

    pairs_updated = 0
    for shift_id, rows in by_shift.items():
        employee_ids = sorted({r["employee_id"] for r in rows})
        if len(employee_ids) < 2:
            continue

        branch_id = rows[0]["branch_id"]
        branch_city = branch_cities.get(branch_id)
        if not branch_city:
            continue
        weekday = _weekday_from_date(rows[0]["date"])

        shift_sales = sum(r["total_sales_ils"] for r in rows)
        shift_profit = sum(r["gross_profit_ils"] for r in rows)
        shift_had_cash_issue = any(r.get("cash_issue") for r in rows)

        for employee_a, employee_b in combinations(employee_ids, 2):
            record_pair_key = pair_key(employee_a, employee_b)
            record_context_key = context_key(branch_city, weekday)
            existing = chemistry_repo.get(record_pair_key, record_context_key)

            new_shifts_together = (existing["shifts_together"] if existing else 0) + 1
            new_total_sales = (existing["total_sales_ils"] if existing else 0.0) + shift_sales
            new_total_profit = (existing["total_profit_ils"] if existing else 0.0) + shift_profit
            new_cash_issues = (existing["cash_issues"] if existing else 0) + (1 if shift_had_cash_issue else 0)
            new_score = _recompute_score(new_shifts_together, new_total_sales, new_total_profit, new_cash_issues)

            if existing is None:
                chemistry_repo.create({
                    "pair_key": record_pair_key,
                    "context_key": record_context_key,
                    "employee_a": min(employee_a, employee_b),
                    "employee_b": max(employee_a, employee_b),
                    "branch_city": branch_city,
                    "weekday": weekday,
                    "shifts_together": new_shifts_together,
                    "total_sales_ils": new_total_sales,
                    "total_profit_ils": new_total_profit,
                    "cash_issues": new_cash_issues,
                    "chemistry_score": new_score,
                })
            else:
                chemistry_repo.update(record_pair_key, record_context_key, {
                    "shifts_together": new_shifts_together,
                    "total_sales_ils": new_total_sales,
                    "total_profit_ils": new_total_profit,
                    "cash_issues": new_cash_issues,
                    "chemistry_score": new_score,
                })
            pairs_updated += 1

    return {"pairs_updated": pairs_updated}


def _weekday_from_date(date_str):
    return date.fromisoformat(date_str).strftime("%A")
