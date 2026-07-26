from ml.twin_reconstruction import reconstruct_twin_scores

SCORING_CONFIG = {
    "categories": {
        "sales_readiness": 0.25, "customer_service": 0.15, "reliability": 0.15, "teamwork": 0.10,
        "initiative": 0.10, "availability": 0.10, "retention_intent": 0.05, "physical_readiness": 0.10,
    }
}

CURRENT_TWIN = {
    "sales_readiness_score": 90.0, "customer_service_score": 85.0, "reliability_score": 80.0,
    "teamwork_score": 70.0, "initiative_score": 65.0, "availability_score": 75.0,
    "retention_intent_score": 60.0, "physical_readiness_score": 88.0,
    # baseline fields differ from current -- current reflects LATER operational blending
    "baseline_sales_readiness_score": 60.0, "baseline_customer_service_score": 60.0,
    "baseline_reliability_score": 60.0, "baseline_physical_readiness_score": 60.0,
    "baseline_teamwork_score": 70.0, "baseline_initiative_score": 65.0,
    "baseline_availability_score": 75.0, "baseline_retention_intent_score": 60.0,
}


def test_no_trailing_history_returns_pure_baseline():
    result = reconstruct_twin_scores([], CURRENT_TWIN, SCORING_CONFIG)

    assert result["sales_readiness_score"] == 60.0
    assert result["customer_service_score"] == 60.0
    assert result["reliability_score"] == 60.0
    assert result["physical_readiness_score"] == 60.0
    assert result["trailing_shifts_count"] == 0
    assert result["profile_confidence"] == 0.35  # compute_confidence(0)


def test_non_operational_categories_never_change_regardless_of_history():
    trailing = [
        {"hours_worked": 8, "total_sales_ils": 2000, "gross_profit_ils": 1200, "cash_issue": False}
        for _ in range(30)
    ]
    result = reconstruct_twin_scores(trailing, CURRENT_TWIN, SCORING_CONFIG)

    assert result["teamwork_score"] == 70.0  # == baseline, never blended
    assert result["initiative_score"] == 65.0
    assert result["availability_score"] == 75.0
    assert result["retention_intent_score"] == 60.0


def test_operational_categories_blend_toward_observed_with_more_history():
    trailing_few = [{"hours_worked": 8, "total_sales_ils": 2000, "gross_profit_ils": 1200, "cash_issue": False}] * 3
    trailing_many = [{"hours_worked": 8, "total_sales_ils": 2000, "gross_profit_ils": 1200, "cash_issue": False}] * 40

    few = reconstruct_twin_scores(trailing_few, CURRENT_TWIN, SCORING_CONFIG)
    many = reconstruct_twin_scores(trailing_many, CURRENT_TWIN, SCORING_CONFIG)

    # More trailing history -> more weight on observed evidence -> the
    # score should move further from the 60.0 baseline (in whichever
    # direction the observed evidence points).
    baseline = 60.0
    assert abs(many["sales_readiness_score"] - baseline) >= abs(few["sales_readiness_score"] - baseline)
    assert many["trailing_shifts_count"] == 40
    assert few["trailing_shifts_count"] == 3


def test_uses_baseline_field_when_present_not_current_score():
    # baseline_sales_readiness_score (60) differs sharply from the CURRENT
    # sales_readiness_score (90) -- with zero trailing history, the
    # reconstruction must use the frozen baseline, not the current
    # (operationally-blended, i.e. "from the future" relative to any
    # historical shift) value.
    result = reconstruct_twin_scores([], CURRENT_TWIN, SCORING_CONFIG)
    assert result["sales_readiness_score"] == 60.0
    assert result["sales_readiness_score"] != CURRENT_TWIN["sales_readiness_score"]


def test_falls_back_to_current_score_when_no_baseline_field_exists():
    twin_without_baseline = {
        "sales_readiness_score": 77.0, "customer_service_score": 77.0, "reliability_score": 77.0,
        "teamwork_score": 77.0, "initiative_score": 77.0, "availability_score": 77.0,
        "retention_intent_score": 77.0, "physical_readiness_score": 77.0,
    }
    result = reconstruct_twin_scores([], twin_without_baseline, SCORING_CONFIG)
    assert result["sales_readiness_score"] == 77.0


def test_deterministic_repeatability():
    trailing = [{"hours_worked": 8, "total_sales_ils": 1500, "gross_profit_ils": 900, "cash_issue": True}] * 5
    first = reconstruct_twin_scores(trailing, CURRENT_TWIN, SCORING_CONFIG)
    second = reconstruct_twin_scores(trailing, CURRENT_TWIN, SCORING_CONFIG)
    assert first == second
