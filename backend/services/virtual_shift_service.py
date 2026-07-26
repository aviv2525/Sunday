"""Shared scoring primitives for the Planning Engine: team-combination
scoring, chemistry lookups, and historical branch/shift-type sales stats.

No LLM involvement anywhere in this module -- every score and prediction
is a documented, deterministic formula over existing data.

These functions are reused by weekly_scheduling_service.py (the weekly
Planning Engine), virtual_shift_simulation_service.py (post-hoc schedule
evaluation), and ml/scoring_interface.py (shadow-mode ML comparison) --
this module has no entry point of its own; the single-shift recommender
that used to live here (get_recommendation and its helpers) was removed
once the weekly Planning Engine superseded it.

Data sources used, and why:
- Branch/shift sales history: shifts.csv/sales.csv via the existing
  tools.business_analysis_tools.load_data() -- genuinely richer historical
  evidence than the still-sparse DynamoDB ShiftPerformance table, which
  only accumulates data going forward from weekly imports.
- Employee chemistry: DynamoDB (EmployeeChemistry), bootstrapped once from
  historical data and updated incrementally per completed week (see
  services/employee_chemistry_service.py) -- never recomputed from the
  full historical dataset on a live planning request.
"""
from datetime import date
from itertools import combinations

import pandas as pd

from repositories.employee_chemistry_repository import EmployeeChemistryRepository
from tools import business_analysis_tools

VALID_SHIFT_TYPES = ["Morning", "Evening"]

# Combination-scoring weights (distinct from ScoringConfig, which scores an
# individual employee's twin -- these weight how much each dimension
# matters when evaluating a TEAM for one shift). Documented, fixed, sums
# to 1.0. Sales/service weighted highest as the direct revenue drivers;
# reliability next as the primary operational-risk input; teamwork,
# availability fit, and chemistry as supporting factors.
COMBINATION_WEIGHTS = {
    "sales_readiness": 0.25,
    "customer_service": 0.20,
    "reliability": 0.20,
    "teamwork": 0.15,
    "availability_fit": 0.10,
    "chemistry": 0.10,
}


def _branch_shift_type_stats(branch_id, shift_type):
    """Historical average sales-per-hour, margin, and shift length for this
    branch + shift type, from the existing shifts.csv/sales.csv operational
    data. Grounds predicted_sales/predicted_gross_profit in real history
    rather than an invented number.
    """
    _, _, shifts, sales, _, _ = business_analysis_tools.load_data()

    branch_shifts = shifts[
        (shifts["branch_id"] == branch_id) & (shifts["shift_type"].str.lower() == shift_type.lower())
    ]
    if branch_shifts.empty:
        return {"avg_sales_per_hour": 0.0, "avg_margin": 0.0, "avg_hours_per_shift": 8.0, "sample_size": 0}

    shift_sales = (
        sales.groupby(["shift_id", "employee_id"])
        .agg(total_sales_ils=("total_sales_ils", "sum"), gross_profit_ils=("gross_profit_ils", "sum"))
        .reset_index()
    )
    merged = branch_shifts.merge(shift_sales, on=["shift_id", "employee_id"], how="left")
    merged[["total_sales_ils", "gross_profit_ils"]] = merged[["total_sales_ils", "gross_profit_ils"]].fillna(0)
    merged["sales_per_hour"] = merged["total_sales_ils"] / merged["hours_worked"].replace(0, 1)

    with_revenue = merged[merged["total_sales_ils"] > 0]
    avg_margin = (
        (with_revenue["gross_profit_ils"] / with_revenue["total_sales_ils"]).mean()
        if not with_revenue.empty else 0.6
    )
    if pd.isna(avg_margin):
        avg_margin = 0.6

    return {
        "avg_sales_per_hour": round(float(merged["sales_per_hour"].mean()), 2),
        "avg_margin": round(float(avg_margin), 4),
        "avg_hours_per_shift": round(float(merged["hours_worked"].mean()), 2),
        "sample_size": int(len(merged)),
    }


def _chemistry_percentile_lookup(branch_city, weekday, chemistry_repo=None):
    """Percentile-ranks every persisted pair's chemistry_score for this
    branch/weekday onto a self-normalizing 0-100 scale (the same
    `.rank(pct=True) * 100` pattern this used before EmployeeChemistry
    existed, rather than inventing arbitrary score bounds).

    Reads EmployeeChemistry (DynamoDB) directly -- chemistry is bootstrapped
    once from historical data and updated incrementally per completed week
    (see services/employee_chemistry_service.py); this function never
    recomputes from the full historical dataset. Returns
    {(employee_a, employee_b): percentile}.
    """
    chemistry_repo = chemistry_repo or EmployeeChemistryRepository()
    matching = [
        record for record in chemistry_repo.list_all()
        if record["branch_city"] == branch_city and record["weekday"] == weekday
    ]
    if not matching:
        return {}

    chemistry_df = pd.DataFrame(matching)
    chemistry_df["percentile"] = chemistry_df["chemistry_score"].rank(pct=True) * 100

    lookup = {}
    for _, row in chemistry_df.iterrows():
        key = tuple(sorted((int(row["employee_a"]), int(row["employee_b"]))))
        lookup[key] = round(float(row["percentile"]), 2)
    return lookup


def _combo_avg(members, field):
    return sum(m["twin"].get(field, 0) or 0 for m in members) / len(members)


def _combo_chemistry(members, chemistry_lookup):
    pairs = list(combinations([m["employee_id"] for m in members], 2))
    if not pairs:
        return 100.0  # a single-person "team" has no chemistry concern
    scores = [chemistry_lookup.get(tuple(sorted(pair)), 50.0) for pair in pairs]  # 50 = neutral, no history
    return sum(scores) / len(scores)


def _clamp(value, low=0.0, high=100.0):
    return max(low, min(high, value))


def _score_combination(members, chemistry_lookup, branch_stats, population_avgs, required_employees):
    avg_sales_readiness = _combo_avg(members, "sales_readiness_score")
    avg_customer_service = _combo_avg(members, "customer_service_score")
    avg_reliability = _combo_avg(members, "reliability_score")
    avg_teamwork = _combo_avg(members, "teamwork_score")
    avg_availability = _combo_avg(members, "availability_score")
    avg_confidence = _combo_avg(members, "profile_confidence")
    chemistry_score = _combo_chemistry(members, chemistry_lookup)

    sales_multiplier = (
        avg_sales_readiness / population_avgs["sales_readiness"]
        if population_avgs["sales_readiness"] else 1.0
    )
    service_multiplier = (
        avg_customer_service / population_avgs["customer_service"]
        if population_avgs["customer_service"] else 1.0
    )

    predicted_sales = round(
        branch_stats["avg_sales_per_hour"] * branch_stats["avg_hours_per_shift"]
        * required_employees * sales_multiplier, 2
    )
    predicted_gross_profit = round(predicted_sales * branch_stats["avg_margin"] * service_multiplier, 2)

    operational_risk = round(_clamp(
        100 - (0.5 * avg_reliability + 0.3 * (avg_confidence * 100) + 0.2 * avg_teamwork)
    ), 2)

    raw_score = (
        avg_sales_readiness * COMBINATION_WEIGHTS["sales_readiness"]
        + avg_customer_service * COMBINATION_WEIGHTS["customer_service"]
        + avg_reliability * COMBINATION_WEIGHTS["reliability"]
        + avg_teamwork * COMBINATION_WEIGHTS["teamwork"]
        + avg_availability * COMBINATION_WEIGHTS["availability_fit"]
        + chemistry_score * COMBINATION_WEIGHTS["chemistry"]
    )
    overall_score = round(raw_score * (0.7 + 0.3 * avg_confidence), 2)

    return {
        "employees": [{"employee_id": m["employee_id"], "full_name": m["full_name"]} for m in members],
        "overall_score": overall_score,
        "predicted_sales_ils": predicted_sales,
        "predicted_gross_profit_ils": predicted_gross_profit,
        "service_score": round(avg_customer_service, 2),
        "chemistry_score": round(chemistry_score, 2),
        "reliability_score": round(avg_reliability, 2),
        "operational_risk": operational_risk,
        "confidence": round(avg_confidence, 4),
        "_sales_readiness": round(avg_sales_readiness, 2),
        "_teamwork": round(avg_teamwork, 2),
        "_availability_fit": round(avg_availability, 2),
    }


def _compute_burnout(shifts, constraints):
    """Per-employee burnout score (0-100): 60% shift-load-vs-max_shifts_per_week
    + 40% longest-consecutive-worked-days-vs-burnout_consecutive_days_threshold.
    Shared by virtual_shift_simulation_service.py (post-hoc evaluation of an
    already-built schedule) and weekly_scheduling_service.py (the "Workload
    Safety" dimension of the Planning Engine's own objective function).
    """
    assignments_by_employee = {}
    for shift in shifts:
        for a in shift["assignments"]:
            entry = assignments_by_employee.setdefault(a["employee_id"], {"full_name": a["employee_name"], "dates": set()})
            entry["dates"].add(shift["date"])

    max_per_week = constraints["max_shifts_per_week"]
    consecutive_threshold = constraints["burnout_consecutive_days_threshold"]
    high_risk_threshold = constraints["burnout_high_risk_threshold"]

    burnout_by_employee = {}
    for employee_id, info in assignments_by_employee.items():
        dates_sorted = sorted(date.fromisoformat(d) for d in info["dates"])
        assigned_shifts = len(dates_sorted)

        longest_streak = 1
        current_streak = 1
        for i in range(1, len(dates_sorted)):
            if (dates_sorted[i] - dates_sorted[i - 1]).days == 1:
                current_streak += 1
                longest_streak = max(longest_streak, current_streak)
            else:
                current_streak = 1

        shift_load_component = min(60.0, (assigned_shifts / max_per_week) * 60.0) if max_per_week else 0.0
        consecutive_component = min(40.0, (longest_streak / consecutive_threshold) * 40.0) if consecutive_threshold else 0.0
        burnout_score = round(min(100.0, shift_load_component + consecutive_component), 2)

        burnout_by_employee[employee_id] = {
            "employee_id": employee_id,
            "full_name": info["full_name"],
            "assigned_shifts": assigned_shifts,
            "longest_consecutive_days": longest_streak,
            "burnout_score": burnout_score,
            "high_risk": burnout_score >= high_risk_threshold,
        }
    return burnout_by_employee
