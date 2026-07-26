"""Shared feature-aggregation logic (Step 14B).

Used by BOTH the historical training pipeline (dataset_builder.py, with
point-in-time reconstructed Twin scores) and the live shadow-mode scoring
interface (scoring_interface.py, with current Twin scores). Centralizing
this in one module is a deliberate defense against training/serving skew --
the single most common real-world ML production bug, and explicitly called
out in docs/step14a_ml_architecture_design.md Section 8. If the feature
list ever changes, it changes here once, for both paths.
"""
from itertools import combinations
from statistics import mean

from ml.config import ALL_TWIN_CATEGORIES, ROLE_CATEGORIES

TWIN_SCORE_FIELDS = [f"{c}_score" for c in ALL_TWIN_CATEGORIES] + ["overall_twin_score"]

FEATURE_COLUMNS = (
    ["staffing_level"]
    + [f"team_avg_{c}" for c in ALL_TWIN_CATEGORIES]
    + ["team_min_sales_readiness_score", "team_max_sales_readiness_score"]
    + ["team_min_reliability_score", "team_max_reliability_score"]
    + ["team_avg_overall_twin_score", "team_avg_profile_confidence"]
    + ["team_avg_tenure_months"]
    + [f"role_{r.lower().replace(' ', '_')}_count" for r in ROLE_CATEGORIES]
    + ["team_avg_trailing_shifts_worked", "team_avg_trailing_sales_per_hour", "team_avg_trailing_cash_issue_rate"]
    + ["n_employees_insufficient_history"]
    + ["chemistry_mean_pct", "chemistry_min_pct"]
)


def _avg(values):
    values = [v for v in values if v is not None]
    return round(mean(values), 4) if values else 0.0


def aggregate_team_features(members, chemistry_lookup=None):
    """members: list of dicts, each with:
      - employee_id, role, tenure_months
      - sales_readiness_score, customer_service_score, reliability_score,
        teamwork_score, availability_score, retention_intent_score,
        initiative_score, physical_readiness_score, overall_twin_score,
        profile_confidence  (point-in-time for training, current for inference)
      - trailing_shifts_count (int; 0 for "insufficient/no history")
      - trailing_sales_per_hour (float or None)
      - trailing_cash_issue_rate (float or None)

    chemistry_lookup: {frozenset({employee_id_a, employee_id_b}): percentile}
        or None if unavailable (e.g. a branch/weekday combination with no
        chemistry history at all -- returns 0.0 for both chemistry features
        in that case, an honest "no signal" value, not a fabricated one).

    Returns a flat dict matching FEATURE_COLUMNS.
    """
    features = {"staffing_level": len(members)}

    for category in ALL_TWIN_CATEGORIES:
        field = f"{category}_score"
        features[f"team_avg_{category}"] = _avg([m.get(field) for m in members])

    sales_scores = [m.get("sales_readiness_score") for m in members if m.get("sales_readiness_score") is not None]
    reliability_scores = [m.get("reliability_score") for m in members if m.get("reliability_score") is not None]
    features["team_min_sales_readiness_score"] = round(min(sales_scores), 4) if sales_scores else 0.0
    features["team_max_sales_readiness_score"] = round(max(sales_scores), 4) if sales_scores else 0.0
    features["team_min_reliability_score"] = round(min(reliability_scores), 4) if reliability_scores else 0.0
    features["team_max_reliability_score"] = round(max(reliability_scores), 4) if reliability_scores else 0.0

    features["team_avg_overall_twin_score"] = _avg([m.get("overall_twin_score") for m in members])
    features["team_avg_profile_confidence"] = _avg([m.get("profile_confidence") for m in members])
    features["team_avg_tenure_months"] = _avg([m.get("tenure_months") for m in members])

    for role in ROLE_CATEGORIES:
        key = f"role_{role.lower().replace(' ', '_')}_count"
        features[key] = sum(1 for m in members if m.get("role") == role)

    features["team_avg_trailing_shifts_worked"] = _avg([m.get("trailing_shifts_count") for m in members])
    features["team_avg_trailing_sales_per_hour"] = _avg([m.get("trailing_sales_per_hour") for m in members])
    features["team_avg_trailing_cash_issue_rate"] = _avg([m.get("trailing_cash_issue_rate") for m in members])
    features["n_employees_insufficient_history"] = sum(1 for m in members if not m.get("trailing_shifts_count"))

    chemistry_lookup = chemistry_lookup or {}
    pair_values = []
    for a, b in combinations([m["employee_id"] for m in members], 2):
        pct = chemistry_lookup.get(frozenset((a, b)))
        if pct is not None:
            pair_values.append(pct)
    features["chemistry_mean_pct"] = round(mean(pair_values), 4) if pair_values else 0.0
    features["chemistry_min_pct"] = round(min(pair_values), 4) if pair_values else 0.0

    return features
