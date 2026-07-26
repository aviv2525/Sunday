"""Historical training dataset builder (Step 14B).

Builds ONE ROW PER HISTORICAL SHIFT (not per employee-shift) by joining:
  - shifts.csv       (which employees worked which shift)
  - sales.csv        (per-employee, per-shift sales -- both the shift-level
                       label AND each employee's own trailing performance)
  - daily_branch_cash.csv (branch-day cash_issue -- both the shift-level
                       label and each employee's trailing cash-issue rate)
  - Employees / DigitalTwins / ScoringConfig (current, live -- role/branch/
                       tenure metadata and the frozen baseline_* scores
                       twin_reconstruction.py blends from)

LEAKAGE PREVENTION (the load-bearing design decision of this module):
Every "trailing_*" feature and the reconstructed Digital Twin for a given
shift is computed using ONLY that employee's OWN shift records with
date STRICTLY BEFORE the target shift's date. Cutoff granularity is
date-level, not timestamp-level -- the source data has no intra-day
ordering, so two shifts on the same calendar date (e.g. a branch's Morning
and Evening shift) are NEVER used as trailing history for each other. This
is a deliberately conservative choice, documented rather than assumed.

The one feature that is intentionally NOT point-in-time is
`deterministic_predicted_sales_ils`, which exists purely as a faithful
benchmark of what the DEPLOYED formula (virtual_shift_service._score_
combination / weekly_scheduling_service, via _branch_shift_type_stats)
actually does today: it uses branch/shift-type-wide historical averages
computed over ALL available data with no time-awareness, and it uses
CURRENT Digital Twin scores regardless of the shift's actual date. This
is real, deployed behavior, not a hypothetical -- reproducing it exactly,
warts and all, is what makes the "ML vs deterministic" comparison in
train_baseline.py meaningful rather than a strawman.

Missing-value handling:
- An employee with zero trailing shifts before cutoff gets pure baseline
  Digital Twin scores (see twin_reconstruction.py) and trailing_sales_per_
  hour / trailing_cash_issue_rate of None -- surfaced in the feature
  vector as NaN, to be imputed at TRAIN time only (median computed on the
  train split, applied to the validation split) by train_baseline.py, so
  imputation itself never leaks the holdout into training.
- A shift row whose assigned employee_id has no Employees record at all
  (should not occur post duplicate-employee-cleanup, but checked
  defensively) is dropped, and the drop is counted and reported in the
  returned build report rather than silently ignored.
"""
import hashlib
from datetime import date as date_cls
from itertools import combinations
from statistics import mean

import pandas as pd

from ml.config import ALL_TWIN_CATEGORIES, ROLE_CATEGORIES, SOURCE_DATA_DIR, VALID_SHIFT_TYPES
from ml.features import aggregate_team_features
from ml.twin_reconstruction import reconstruct_twin_scores
from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.employee_repository import EmployeeRepository
from repositories.scoring_config_repository import ScoringConfigRepository

REQUIRED_SOURCE_FILES = ["shifts.csv", "sales.csv", "daily_branch_cash.csv"]


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_file_hashes(data_dir=SOURCE_DATA_DIR):
    return {name: file_sha256(data_dir / name) for name in REQUIRED_SOURCE_FILES}


def load_source_frames(data_dir=SOURCE_DATA_DIR):
    shifts = pd.read_csv(data_dir / "shifts.csv", encoding="utf-8-sig")
    sales = pd.read_csv(data_dir / "sales.csv", encoding="utf-8-sig")
    cash = pd.read_csv(data_dir / "daily_branch_cash.csv", encoding="utf-8-sig")
    return shifts, sales, cash


def _parse_bool(value):
    return str(value).strip().lower() in {"true", "1", "yes"}


def _build_per_employee_history(shifts_df, sales_df, cash_issue_by_branch_date):
    """{employee_id: sorted list of {date, hours_worked, total_sales_ils,
    gross_profit_ils, cash_issue}} -- one record per (employee, shift) they
    worked, this employee's own attributed sales only (sales.csv is
    per-employee, not shared across the team).
    """
    per_employee_sales = (
        sales_df.groupby(["shift_id", "employee_id"])
        .agg(total_sales_ils=("total_sales_ils", "sum"), gross_profit_ils=("gross_profit_ils", "sum"))
        .reset_index()
    )

    merged = shifts_df.merge(per_employee_sales, on=["shift_id", "employee_id"], how="left")
    merged[["total_sales_ils", "gross_profit_ils"]] = merged[["total_sales_ils", "gross_profit_ils"]].fillna(0.0)

    history = {}
    for row in merged.itertuples(index=False):
        cash_issue = cash_issue_by_branch_date.get((row.branch_id, row.date), False)
        history.setdefault(row.employee_id, []).append({
            "date": row.date,
            "hours_worked": float(row.hours_worked),
            "total_sales_ils": float(row.total_sales_ils),
            "gross_profit_ils": float(row.gross_profit_ils),
            "cash_issue": cash_issue,
        })

    for employee_id in history:
        history[employee_id].sort(key=lambda r: r["date"])
    return history


def _trailing_records(history_for_employee, cutoff_date):
    return [r for r in history_for_employee if r["date"] < cutoff_date]


def _trailing_performance(trailing):
    if not trailing:
        return None, None
    sales_per_hour_values = [r["total_sales_ils"] / r["hours_worked"] if r["hours_worked"] else 0.0 for r in trailing]
    cash_issue_values = [1.0 if r["cash_issue"] else 0.0 for r in trailing]
    return mean(sales_per_hour_values), mean(cash_issue_values)


def _point_in_time_chemistry(branch_id, weekday, cutoff_date, shifts_df, sales_df, cash_issue_by_branch_date):
    """Mirrors tools.business_analysis_tools.calculate_employee_chemistry's
    formula shape (avg_sales*0.0005 + avg_profit*0.0007 + shifts_together*5
    - cash_issues*10, then percentile-ranked), but restricted to shift_ids
    strictly before cutoff_date -- the existing function has no time
    awareness at all, so it cannot be reused directly without leaking the
    future into every historical row's chemistry feature.

    Returns {frozenset({employee_a, employee_b}): percentile} for this
    branch+weekday's history as of cutoff_date, or {} if there isn't any.
    """
    branch_shifts = shifts_df[
        (shifts_df["branch_id"] == branch_id)
        & (shifts_df["weekday"].str.lower() == weekday.lower())
        & (shifts_df["date"] < cutoff_date)
    ]
    if branch_shifts.empty:
        return {}

    shift_sales = (
        sales_df.groupby("shift_id")
        .agg(shift_sales=("total_sales_ils", "sum"), shift_profit=("gross_profit_ils", "sum"))
        .reset_index()
    )
    merged = branch_shifts.merge(shift_sales, on="shift_id", how="left")
    merged[["shift_sales", "shift_profit"]] = merged[["shift_sales", "shift_profit"]].fillna(0.0)

    pair_stats = {}
    for shift_id, group in merged.groupby("shift_id"):
        employees_in_shift = sorted(group["employee_id"].unique())
        if len(employees_in_shift) < 2:
            continue
        shift_sales_total = group["shift_sales"].max()
        shift_profit_total = group["shift_profit"].max()
        row_date = group["date"].iloc[0]
        row_branch = group["branch_id"].iloc[0]
        cash_issue = cash_issue_by_branch_date.get((row_branch, row_date), False)

        for a, b in combinations(employees_in_shift, 2):
            key = (a, b)
            stats = pair_stats.setdefault(key, {"shifts_together": 0, "total_sales": 0.0, "total_profit": 0.0, "cash_issues": 0})
            stats["shifts_together"] += 1
            stats["total_sales"] += shift_sales_total
            stats["total_profit"] += shift_profit_total
            stats["cash_issues"] += 1 if cash_issue else 0

    if not pair_stats:
        return {}

    rows = []
    for (a, b), stats in pair_stats.items():
        shifts_together = stats["shifts_together"]
        avg_sales = stats["total_sales"] / shifts_together
        avg_profit = stats["total_profit"] / shifts_together
        chemistry_score = avg_sales * 0.0005 + avg_profit * 0.0007 + shifts_together * 5 - stats["cash_issues"] * 10
        rows.append({"a": a, "b": b, "chemistry_score": chemistry_score})

    chemistry_df = pd.DataFrame(rows)
    chemistry_df["percentile"] = chemistry_df["chemistry_score"].rank(pct=True) * 100
    return {frozenset((r.a, r.b)): round(float(r.percentile), 2) for r in chemistry_df.itertuples(index=False)}


def build_dataset(data_dir=SOURCE_DATA_DIR, employee_repo=None, digital_twin_repo=None, scoring_config_repo=None):
    """Returns (dataframe, build_report). build_report documents exactly
    what was used and how edge cases were handled -- see module docstring.
    """
    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()
    scoring_config_repo = scoring_config_repo or ScoringConfigRepository()

    shifts_df, sales_df, cash_df = load_source_frames(data_dir)

    employees_by_id = {e["employee_id"]: e for e in employee_repo.list_all()}
    twins_by_id = {t["employee_id"]: t for t in digital_twin_repo.list_all()}
    scoring_config = scoring_config_repo.get_current()

    cash_df["cash_issue_bool"] = cash_df["cash_issue"].apply(_parse_bool)
    cash_issue_by_branch_date = {
        (row.branch_id, row.date): row.cash_issue_bool for row in cash_df.itertuples(index=False)
    }

    per_employee_history = _build_per_employee_history(shifts_df, sales_df, cash_issue_by_branch_date)

    shift_level_sales = (
        sales_df.groupby("shift_id")
        .agg(actual_sales_ils=("total_sales_ils", "sum"), actual_gross_profit_ils=("gross_profit_ils", "sum"))
        .reset_index()
    )
    shift_level_sales_by_id = {row.shift_id: row for row in shift_level_sales.itertuples(index=False)}

    shift_groups = shifts_df.groupby("shift_id")
    chemistry_cache = {}

    rows = []
    dropped_missing_employee = 0
    dropped_no_sales_data = 0

    for shift_id, group in shift_groups:
        first = group.iloc[0]
        branch_id = int(first["branch_id"])
        weekday = first["weekday"]
        shift_type = first["shift_type"]
        shift_date = first["date"]

        if shift_type not in VALID_SHIFT_TYPES:
            continue

        employee_ids = sorted(int(e) for e in group["employee_id"].unique())
        members = []
        skip_shift = False
        for employee_id in employee_ids:
            employee = employees_by_id.get(employee_id)
            if employee is None:
                dropped_missing_employee += 1
                skip_shift = True
                break
            twin = twins_by_id.get(employee_id, {})
            trailing = _trailing_records(per_employee_history.get(employee_id, []), shift_date)
            reconstructed = reconstruct_twin_scores(
                [{"hours_worked": r["hours_worked"], "total_sales_ils": r["total_sales_ils"],
                  "gross_profit_ils": r["gross_profit_ils"], "cash_issue": r["cash_issue"]} for r in trailing],
                twin, scoring_config,
            )
            trailing_sales_per_hour, trailing_cash_issue_rate = _trailing_performance(trailing)

            member = {
                "employee_id": employee_id,
                "role": employee.get("role"),
                "tenure_months": employee.get("tenure_months", 0),
                "trailing_shifts_count": reconstructed["trailing_shifts_count"],
                "trailing_sales_per_hour": trailing_sales_per_hour,
                "trailing_cash_issue_rate": trailing_cash_issue_rate,
                "overall_twin_score": reconstructed["overall_twin_score"],
                "profile_confidence": reconstructed["profile_confidence"],
            }
            for category in ALL_TWIN_CATEGORIES:
                member[f"{category}_score"] = reconstructed[f"{category}_score"]
            members.append(member)

        if skip_shift:
            continue

        chemistry_key = (branch_id, weekday, shift_date)
        if chemistry_key not in chemistry_cache:
            chemistry_cache[chemistry_key] = _point_in_time_chemistry(
                branch_id, weekday, shift_date, shifts_df, sales_df, cash_issue_by_branch_date,
            )
        chemistry_lookup = chemistry_cache[chemistry_key]

        features = aggregate_team_features(members, chemistry_lookup)

        sales_row = shift_level_sales_by_id.get(shift_id)
        if sales_row is None:
            dropped_no_sales_data += 1
            continue

        total_hours = group["hours_worked"].sum()
        actual_sales_ils = float(sales_row.actual_sales_ils)
        actual_gross_profit_ils = float(sales_row.actual_gross_profit_ils)
        actual_sales_per_hour = actual_sales_ils / total_hours if total_hours else 0.0
        cash_issue_label = cash_issue_by_branch_date.get((branch_id, shift_date), False)

        rows.append({
            "shift_id": int(shift_id),
            "date": shift_date,
            "branch_id": branch_id,
            "branch_city": first["branch_city"],
            "shift_type": shift_type,
            "weekday": weekday,
            "month": shift_date[:7],
            "assigned_employee_ids": ",".join(str(e) for e in employee_ids),
            **features,
            "actual_sales_ils": actual_sales_ils,
            "actual_gross_profit_ils": actual_gross_profit_ils,
            "actual_sales_per_hour": actual_sales_per_hour,
            "cash_issue": cash_issue_label,
        })

    dataset = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)

    build_report = {
        "source_data_dir": str(data_dir),
        "source_file_hashes": source_file_hashes(data_dir),
        "shift_rows_in_source": len(shifts_df),
        "distinct_shifts_in_source": shifts_df["shift_id"].nunique(),
        "rows_built": len(dataset),
        "dropped_missing_employee_metadata": dropped_missing_employee,
        "dropped_no_sales_data": dropped_no_sales_data,
        "date_range": [dataset["date"].min(), dataset["date"].max()] if not dataset.empty else [None, None],
        "cutoff_granularity": "date-level; same-calendar-day shifts are never used as trailing history for each other",
    }
    return dataset, build_report
