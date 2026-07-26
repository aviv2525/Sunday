from ml.features import aggregate_team_features


def _member(employee_id, role="employee", tenure=12, sales=70.0, reliability=70.0, trailing_shifts=10,
            trailing_sph=100.0, trailing_cir=0.05):
    return {
        "employee_id": employee_id, "role": role, "tenure_months": tenure,
        "sales_readiness_score": sales, "customer_service_score": 70.0, "reliability_score": reliability,
        "teamwork_score": 70.0, "availability_score": 70.0, "initiative_score": 70.0,
        "retention_intent_score": 70.0, "physical_readiness_score": 70.0,
        "overall_twin_score": 70.0, "profile_confidence": 0.8,
        "trailing_shifts_count": trailing_shifts, "trailing_sales_per_hour": trailing_sph,
        "trailing_cash_issue_rate": trailing_cir,
    }


def test_basic_aggregation_mean_min_max():
    members = [_member(1, sales=60.0), _member(2, sales=90.0)]
    features = aggregate_team_features(members)

    assert features["staffing_level"] == 2
    assert features["team_avg_sales_readiness"] == 75.0
    assert features["team_min_sales_readiness_score"] == 60.0
    assert features["team_max_sales_readiness_score"] == 90.0


def test_role_counts_only_known_roles():
    members = [_member(1, role="shift_manager"), _member(2, role="employee"), _member(3, role="employee")]
    features = aggregate_team_features(members)

    assert features["role_shift_manager_count"] == 1
    assert features["role_employee_count"] == 2


def test_unseen_role_does_not_crash_and_is_uncounted():
    """An employee with a role that isn't one of ROLE_CATEGORIES (e.g. a
    future/unexpected title) must never crash feature aggregation -- it
    simply isn't counted in any role bucket. This is the "unseen
    categorical value" case for the feature layer.
    """
    members = [_member(1, role="Regional Director"), _member(2, role="employee")]
    features = aggregate_team_features(members)

    assert features["role_employee_count"] == 1
    total_known_role_counts = sum(v for k, v in features.items() if k.startswith("role_"))
    assert total_known_role_counts == 1  # the Regional Director is invisible to role features, not miscounted


def test_empty_team_returns_zeroed_features_not_a_crash():
    features = aggregate_team_features([])
    assert features["staffing_level"] == 0
    assert features["team_avg_sales_readiness"] == 0.0
    assert features["chemistry_mean_pct"] == 0.0


def test_chemistry_missing_pair_defaults_to_no_signal():
    members = [_member(1), _member(2)]
    features = aggregate_team_features(members, chemistry_lookup={})
    assert features["chemistry_mean_pct"] == 0.0
    assert features["chemistry_min_pct"] == 0.0


def test_chemistry_uses_lookup_when_present():
    members = [_member(1), _member(2), _member(3)]
    chemistry_lookup = {
        frozenset((1, 2)): 80.0,
        frozenset((1, 3)): 40.0,
        frozenset((2, 3)): 60.0,
    }
    features = aggregate_team_features(members, chemistry_lookup)
    assert features["chemistry_mean_pct"] == 60.0
    assert features["chemistry_min_pct"] == 40.0


def test_insufficient_history_counted():
    members = [_member(1, trailing_shifts=0, trailing_sph=None, trailing_cir=None), _member(2, trailing_shifts=5)]
    features = aggregate_team_features(members)
    assert features["n_employees_insufficient_history"] == 1
    # None values are excluded from the average, not treated as zero
    assert features["team_avg_trailing_sales_per_hour"] == 100.0
