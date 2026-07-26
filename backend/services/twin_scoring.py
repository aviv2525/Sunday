"""Deterministic Digital Twin scoring: questionnaire answers -> category
scores -> overall score, using the versioned rubric (config/questionnaire_
scoring_rubric.json) and the live ScoringConfig.

Used only to generate a brand-new employee's INITIAL Digital Twin during
onboarding. Migrated employees' existing scores are never recalculated by
this module -- see backend/scripts/migrate_data.py, which writes them
directly from the prepared dataset.
"""
import json
from pathlib import Path

RUBRIC_PATH = Path(__file__).resolve().parents[1] / "config" / "questionnaire_scoring_rubric.json"

_rubric_cache = None


def load_rubric():
    global _rubric_cache
    if _rubric_cache is None:
        with open(RUBRIC_PATH, encoding="utf-8") as f:
            _rubric_cache = json.load(f)
    return _rubric_cache


def compute_category_scores(answers_by_question_id, rubric=None):
    """answers_by_question_id: {question_id: answer_string}.

    Returns {category: score} for all 8 categories, each the plain average
    of its assigned questions' point values (0-100), per the rubric.

    Raises ValueError if a question has no answer, or an answer isn't one
    of that question's allowed options in the rubric.
    """
    rubric = rubric or load_rubric()
    totals = {category: [] for category in rubric["categories"]}

    for question_id, entry in rubric["questions"].items():
        answer = answers_by_question_id.get(question_id)
        if answer is None:
            raise ValueError(f"Missing answer for {question_id}")

        scores = entry["scores"]
        if answer not in scores:
            raise ValueError(f"Answer {answer!r} is not a valid option for {question_id}")

        totals[entry["category"]].append(scores[answer])

    return {
        category: round(sum(values) / len(values), 2)
        for category, values in totals.items()
    }


def compute_overall_score(category_scores, scoring_config):
    """Weighted sum of category scores using ScoringConfig.categories
    weights. category_scores keys are bare category names (e.g.
    "sales_readiness"), matching scoring_config["categories"]'s keys.
    """
    weights = scoring_config["categories"]
    total = sum(category_scores[category] * weight for category, weight in weights.items())
    return round(total, 2)


def compute_confidence(completed_shifts):
    """min(0.95, 0.35 + completed_shifts / 120).

    This is the same rule already verified (Step 5 migration) to exactly
    reproduce the migrated dataset's profile_confidence values. It is
    implemented directly here rather than eval()'d from ScoringConfig's
    descriptive confidence_rule string, and must be kept in sync with it
    by convention. For a brand-new onboarding employee, completed_shifts=0,
    so this evaluates to exactly 0.35.
    """
    return round(min(0.95, 0.35 + completed_shifts / 120), 4)


def category_score_field_name(category):
    """"sales_readiness" -> "sales_readiness_score", matching the
    DigitalTwins item field naming used throughout the app.
    """
    return f"{category}_score"


# ---------------------------------------------------------------------------
# Operational (post-onboarding) scoring: weekly completed-shift evidence
# ---------------------------------------------------------------------------

# Only these 4 categories have a genuine, non-fabricated signal in the
# project's existing operational data (shifts.csv/sales.csv joined per
# shift+employee, plus branch-level daily cash reconciliation). teamwork is
# deliberately excluded despite being listed as a "likely affected" category
# in the product brief: there is no peer-interaction, collaboration, or
# manager-rating field anywhere in the current data model, so scoring it
# from shift data would be fabricated evidence. availability, retention_
# intent, and initiative are excluded for the same reason and are never
# touched by weekly recalculation -- they remain exactly as the
# questionnaire (or migration) set them.
OPERATIONAL_CATEGORIES = ["sales_readiness", "customer_service", "reliability", "physical_readiness"]

# Normalization anchors, grounded in the actual observed distribution of the
# project's shift/sales data (see Step 8 inspection): hours_worked ranges
# 5-9 (mean 7.4), sales_per_hour ranges 0-557 (median 81, p75 137), margin
# (gross_profit/total_sales) clusters 0.55-0.70 (max observed 0.699), branch-
# day cash_issue rate is ~4.3%.
SALES_PER_HOUR_100_POINT_ANCHOR = 200.0  # ILS/hour scoring 100 points (above p75)
MARGIN_LOWER_BOUND = 0.55                # scores 0 points
MARGIN_UPPER_BOUND = 0.70                # scores 100 points (~observed max)
MAX_HOURS_PER_SHIFT = 9.0                # scores 100 points (observed max shift length)

# How quickly operational evidence overtakes the questionnaire baseline.
# 0 completed shifts -> 0 (pure baseline, matches onboarding exactly).
# Grows linearly and caps at 0.70, so operational data can never fully
# replace the baseline (at least 30% questionnaire influence always
# remains), and a single week's shifts (a handful of records) only nudge
# the score slightly rather than overwriting it.
OPERATIONAL_WEIGHT_SHIFTS_DIVISOR = 60.0
OPERATIONAL_WEIGHT_CAP = 0.70


def _clamp(value, low=0.0, high=100.0):
    return max(low, min(high, value))


def compute_observed_category_scores(shift_records):
    """shift_records: list of dicts with hours_worked, total_sales_ils,
    gross_profit_ils, and optionally cash_issue -- typically ALL of an
    employee's historical ShiftPerformance records (not just the latest
    weekly import), so operational scores reflect their full history.

    Returns {category: score} (0-100) for exactly the 4 categories with
    genuine operational evidence: sales_readiness, customer_service,
    reliability, physical_readiness. Returns {} if shift_records is empty.
    """
    if not shift_records:
        return {}

    sales_per_hour_values = []
    margin_values = []
    hours_values = []
    cash_issue_count = 0

    for record in shift_records:
        hours = record["hours_worked"]
        hours_values.append(hours)
        sales_per_hour_values.append(record["total_sales_ils"] / hours if hours else 0.0)
        if record["total_sales_ils"] > 0:
            margin_values.append(record["gross_profit_ils"] / record["total_sales_ils"])
        if record.get("cash_issue"):
            cash_issue_count += 1

    avg_sales_per_hour = sum(sales_per_hour_values) / len(sales_per_hour_values)
    avg_margin = sum(margin_values) / len(margin_values) if margin_values else MARGIN_LOWER_BOUND
    avg_hours_per_shift = sum(hours_values) / len(hours_values)
    cash_issue_rate = cash_issue_count / len(shift_records)

    sales_readiness = _clamp(avg_sales_per_hour / SALES_PER_HOUR_100_POINT_ANCHOR * 100)
    customer_service = _clamp(
        (avg_margin - MARGIN_LOWER_BOUND) / (MARGIN_UPPER_BOUND - MARGIN_LOWER_BOUND) * 100
    )
    reliability = _clamp((1 - cash_issue_rate) * 100)
    physical_readiness = _clamp(avg_hours_per_shift / MAX_HOURS_PER_SHIFT * 100)

    return {
        "sales_readiness": round(sales_readiness, 2),
        "customer_service": round(customer_service, 2),
        "reliability": round(reliability, 2),
        "physical_readiness": round(physical_readiness, 2),
    }


def compute_operational_weight(completed_shifts_total):
    """Capped, growing influence of operational data. See
    OPERATIONAL_WEIGHT_CAP/_DIVISOR above for the reasoning."""
    return round(min(OPERATIONAL_WEIGHT_CAP, completed_shifts_total / OPERATIONAL_WEIGHT_SHIFTS_DIVISOR), 4)


def blend_score(baseline_score, observed_score, operational_weight):
    """Weighted blend of the preserved questionnaire baseline and the
    observed operational score for one category.
    """
    return round((1 - operational_weight) * baseline_score + operational_weight * observed_score, 2)
