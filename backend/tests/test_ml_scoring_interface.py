"""Tests for ml.scoring_interface (shadow mode only -- never wired into
the live Planning Engine). Against isolated Test*-prefixed DynamoDB tables
(see tests/conftest.py); business_analysis_tools is monkeypatched with
synthetic data exactly as test_virtual_shift_service.py does.
"""
from datetime import date, timedelta

import joblib
import pandas as pd
import pytest

from ml import scoring_interface, train_baseline
from ml.features import FEATURE_COLUMNS
from services import virtual_shift_service as vs_module

FUTURE_DATE = (date.today() + timedelta(days=7)).isoformat()
BRANCH_ID = 1
BRANCH_CITY = "Tel Aviv"


def _employees_df():
    return pd.DataFrame([{"employee_id": e, "full_name": f"Employee {e}", "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY} for e in [9601, 9602]])


def _branches_df():
    return pd.DataFrame([{"branch_id": BRANCH_ID, "city": BRANCH_CITY}])


@pytest.fixture
def operational_data(monkeypatch):
    def fake_load_data(data_dir=None):
        empty = pd.DataFrame(columns=["shift_id", "date", "weekday", "shift_type", "branch_id", "branch_city", "employee_id", "employee_name", "hours_worked"])
        return _employees_df(), _branches_df(), empty, pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    monkeypatch.setattr(vs_module.business_analysis_tools, "load_data", fake_load_data)


def _seed_employee(employee_repo, digital_twin_repo, employee_id):
    employee_repo.create({
        "employee_id": employee_id, "full_name": f"Employee {employee_id}", "gender": "Female", "age": 28,
        "role": "employee", "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY, "tenure_months": 12, "status": "active",
    })
    digital_twin_repo.create({
        "employee_id": employee_id,
        "sales_readiness_score": 70.0, "customer_service_score": 70.0, "reliability_score": 70.0,
        "teamwork_score": 70.0, "initiative_score": 70.0, "availability_score": 70.0,
        "retention_intent_score": 70.0, "physical_readiness_score": 70.0,
        "overall_twin_score": 70.0, "profile_confidence": 0.8, "completed_shifts_total": 15,
        "sales_per_hour_ils": 90.0, "twin_version": 1,
    })


def _train_tiny_model_artifact(version_dir):
    import numpy as np
    rng = np.random.default_rng(1)
    rows = []
    for i, d in enumerate(pd.date_range("2026-01-01", periods=30).strftime("%Y-%m-%d")):
        row = {col: float(rng.uniform(40, 90)) for col in FEATURE_COLUMNS}
        row["date"] = d
        row["actual_sales_ils"] = row["team_avg_sales_readiness"] * 10
        rows.append(row)
    dataset = pd.DataFrame(rows)
    train_df, val_df, _ = train_baseline.time_based_split(dataset, holdout_fraction=0.2)
    result = train_baseline.train_linear_baseline(train_df, val_df, "actual_sales_ils")

    (version_dir / "models").mkdir(parents=True, exist_ok=True)
    joblib.dump({k: v for k, v in result.items() if k != "predictions"}, version_dir / "models" / "linear_baseline_sales_ils.joblib")


def test_fallback_when_no_model_artifact(tmp_path, employee_repo, digital_twin_repo, operational_data):
    _seed_employee(employee_repo, digital_twin_repo, 9601)
    result = scoring_interface.score_candidate_shift(
        BRANCH_ID, FUTURE_DATE, "Morning", [9601],
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, artifacts_dir=tmp_path,
    )

    assert result["deterministic_prediction"] is not None  # deterministic side still works
    assert result["ml_prediction"] is None
    assert "no trained model" in result["fallback_reason"]


def test_fallback_when_unknown_branch(employee_repo, digital_twin_repo, operational_data, tmp_path):
    result = scoring_interface.score_candidate_shift(
        999, FUTURE_DATE, "Morning", [9601],
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, artifacts_dir=tmp_path,
    )
    assert result["fallback_reason"] is not None
    assert "unknown branch_id" in result["fallback_reason"]
    assert result["ml_prediction"] is None
    assert result["deterministic_prediction"] is None


def test_fallback_when_employee_not_found(employee_repo, digital_twin_repo, operational_data, tmp_path):
    result = scoring_interface.score_candidate_shift(
        BRANCH_ID, FUTURE_DATE, "Morning", [424242],
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, artifacts_dir=tmp_path,
    )
    assert "not found" in result["fallback_reason"]


def test_never_raises_on_malformed_branch_id(employee_repo, digital_twin_repo, operational_data, tmp_path):
    result = scoring_interface.score_candidate_shift(
        "not-a-branch", FUTURE_DATE, "Morning", [9601],
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, artifacts_dir=tmp_path,
    )
    assert result["fallback_reason"] is not None  # returned cleanly, no exception


def test_never_raises_on_malformed_date(employee_repo, digital_twin_repo, operational_data, tmp_path):
    result = scoring_interface.score_candidate_shift(
        BRANCH_ID, "not-a-date", "Morning", [9601],
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, artifacts_dir=tmp_path,
    )
    assert result["fallback_reason"] is not None


def test_successful_scoring_with_trained_model(tmp_path, employee_repo, digital_twin_repo, operational_data):
    _seed_employee(employee_repo, digital_twin_repo, 9601)
    _seed_employee(employee_repo, digital_twin_repo, 9602)

    version_dir = tmp_path / "v1_test"
    _train_tiny_model_artifact(version_dir)

    result = scoring_interface.score_candidate_shift(
        BRANCH_ID, FUTURE_DATE, "Morning", [9601, 9602],
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, artifacts_dir=tmp_path,
    )

    assert result["fallback_reason"] is None
    assert result["deterministic_prediction"] is not None
    assert result["ml_prediction"] is not None
    assert "predicted_sales_ils" in result["ml_prediction"]
    assert result["model_version"] == "v1_test"
    assert result["difference"]["predicted_sales_ils_delta"] == pytest.approx(
        result["ml_prediction"]["predicted_sales_ils"] - result["deterministic_prediction"]["predicted_sales_ils"]
    )


def test_uses_latest_model_version_when_multiple_exist(tmp_path, employee_repo, digital_twin_repo, operational_data):
    _seed_employee(employee_repo, digital_twin_repo, 9601)
    _train_tiny_model_artifact(tmp_path / "v1_20260101_000000")
    _train_tiny_model_artifact(tmp_path / "v1_20260601_000000")

    result = scoring_interface.score_candidate_shift(
        BRANCH_ID, FUTURE_DATE, "Morning", [9601],
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, artifacts_dir=tmp_path,
    )
    assert result["model_version"] == "v1_20260601_000000"  # lexicographically (and chronologically) latest
