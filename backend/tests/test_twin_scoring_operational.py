"""Tests for the operational (post-onboarding, weekly-shift-driven) half of
the scoring module. Pure functions -- no DynamoDB dependency.
"""
import pytest

from services.twin_scoring import (
    OPERATIONAL_CATEGORIES,
    blend_score,
    compute_observed_category_scores,
    compute_operational_weight,
)


def _record(hours_worked=8.0, total_sales_ils=800.0, gross_profit_ils=500.0, cash_issue=False):
    return {
        "hours_worked": hours_worked,
        "total_sales_ils": total_sales_ils,
        "gross_profit_ils": gross_profit_ils,
        "cash_issue": cash_issue,
    }


def test_empty_records_returns_empty_dict():
    assert compute_observed_category_scores([]) == {}


def test_returns_exactly_the_4_evidence_backed_categories():
    scores = compute_observed_category_scores([_record()])
    assert set(scores.keys()) == set(OPERATIONAL_CATEGORIES)
    assert "teamwork" not in scores
    assert "availability" not in scores
    assert "retention_intent" not in scores
    assert "initiative" not in scores


def test_high_sales_per_hour_scores_high_sales_readiness():
    # 200 ILS/hour is the documented 100-point anchor
    scores = compute_observed_category_scores([_record(hours_worked=8, total_sales_ils=1600)])
    assert scores["sales_readiness"] == 100.0


def test_zero_sales_scores_zero_sales_readiness():
    scores = compute_observed_category_scores([_record(hours_worked=8, total_sales_ils=0, gross_profit_ils=0)])
    assert scores["sales_readiness"] == 0.0


def test_high_margin_scores_high_customer_service():
    # margin = gross_profit/total_sales = 0.70 is the documented 100-point anchor
    scores = compute_observed_category_scores([_record(total_sales_ils=1000, gross_profit_ils=700)])
    assert scores["customer_service"] == 100.0


def test_low_margin_scores_zero_customer_service():
    # margin = 0.55 is the documented 0-point floor
    scores = compute_observed_category_scores([_record(total_sales_ils=1000, gross_profit_ils=550)])
    assert scores["customer_service"] == 0.0


def test_no_cash_issues_scores_perfect_reliability():
    records = [_record(cash_issue=False) for _ in range(5)]
    scores = compute_observed_category_scores(records)
    assert scores["reliability"] == 100.0


def test_all_cash_issues_scores_zero_reliability():
    records = [_record(cash_issue=True) for _ in range(5)]
    scores = compute_observed_category_scores(records)
    assert scores["reliability"] == 0.0


def test_partial_cash_issues_scores_proportionally():
    records = [_record(cash_issue=True)] + [_record(cash_issue=False) for _ in range(3)]
    scores = compute_observed_category_scores(records)
    assert scores["reliability"] == 75.0  # 1/4 issue rate -> 75% reliable


def test_max_hours_scores_full_physical_readiness():
    # 9 hours is the documented 100-point anchor (observed max shift length)
    scores = compute_observed_category_scores([_record(hours_worked=9)])
    assert scores["physical_readiness"] == 100.0


def test_scores_are_clamped_to_0_100_even_with_extreme_input():
    # gross_profit > total_sales shouldn't happen (rejected by validation),
    # but the pure scoring function itself must never emit out-of-range
    # values regardless of what it's handed.
    scores = compute_observed_category_scores([_record(hours_worked=20, total_sales_ils=1, gross_profit_ils=1)])
    assert 0 <= scores["physical_readiness"] <= 100


def test_compute_observed_category_scores_is_deterministic():
    records = [_record(), _record(hours_worked=6, total_sales_ils=400, gross_profit_ils=200)]
    assert compute_observed_category_scores(records) == compute_observed_category_scores(records)


# ---------------------------------------------------------------------------
# compute_operational_weight
# ---------------------------------------------------------------------------

def test_operational_weight_zero_shifts_is_zero():
    assert compute_operational_weight(0) == 0.0


def test_operational_weight_grows_with_shifts():
    assert compute_operational_weight(30) > compute_operational_weight(10)


def test_operational_weight_caps_at_070():
    assert compute_operational_weight(10_000) == 0.70


def test_operational_weight_never_exceeds_cap_near_boundary():
    # cap (0.70) is reached once completed_shifts/60 >= 0.70, i.e. at 42 shifts
    assert compute_operational_weight(42) == 0.70
    assert compute_operational_weight(41) < 0.70


# ---------------------------------------------------------------------------
# blend_score
# ---------------------------------------------------------------------------

def test_blend_score_zero_weight_is_pure_baseline():
    assert blend_score(baseline_score=70, observed_score=20, operational_weight=0.0) == 70


def test_blend_score_full_weight_is_pure_observed():
    assert blend_score(baseline_score=70, observed_score=20, operational_weight=1.0) == 20


def test_blend_score_partial_weight_is_weighted_average():
    result = blend_score(baseline_score=80, observed_score=40, operational_weight=0.5)
    assert result == 60.0


def test_blend_score_one_week_of_shifts_only_nudges_not_replaces():
    # a brand-new employee's first week (say 5 shifts) should barely move
    # the baseline, not replace it
    weight = compute_operational_weight(5)
    result = blend_score(baseline_score=80, observed_score=20, operational_weight=weight)
    assert result > 70  # still close to baseline, nowhere near observed
