import numpy as np
import pandas as pd
import pytest

from ml import train_baseline
from ml.features import FEATURE_COLUMNS


def _synthetic_dataset(n=40, seed=7):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2026-01-01", periods=n, freq="D").strftime("%Y-%m-%d")

    rows = []
    for i, d in enumerate(dates):
        row = {col: float(rng.uniform(40, 90)) for col in FEATURE_COLUMNS}
        row["staffing_level"] = 2
        row["date"] = d
        row["branch_id"] = 1
        row["branch_city"] = "Tel Aviv" if i % 2 == 0 else "Haifa"
        row["shift_type"] = "Morning" if i % 2 == 0 else "Evening"
        row["weekday"] = pd.Timestamp(d).strftime("%A")
        row["month"] = d[:7]
        row["assigned_employee_ids"] = "101,102"
        # a real, learnable signal: sales scales with team_avg_sales_readiness
        row["actual_sales_ils"] = row["team_avg_sales_readiness"] * 20 + rng.normal(0, 5)
        row["actual_sales_per_hour"] = row["actual_sales_ils"] / 16
        row["actual_gross_profit_ils"] = row["actual_sales_ils"] * 0.6
        row["cash_issue"] = bool(rng.random() < 0.1)
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Time-based split
# ---------------------------------------------------------------------------

def test_time_based_split_no_date_appears_in_both_sides():
    dataset = _synthetic_dataset(40)
    train_df, val_df, split_date = train_baseline.time_based_split(dataset, holdout_fraction=0.2)

    assert set(train_df["date"]).isdisjoint(set(val_df["date"]))
    assert train_df["date"].max() < split_date
    assert val_df["date"].min() == split_date
    assert len(train_df) + len(val_df) == len(dataset)


def test_time_based_split_val_is_chronologically_after_train():
    dataset = _synthetic_dataset(40)
    train_df, val_df, _ = train_baseline.time_based_split(dataset, holdout_fraction=0.25)
    assert train_df["date"].max() < val_df["date"].min()


def test_time_based_split_requires_multiple_dates():
    dataset = _synthetic_dataset(5)
    dataset["date"] = "2026-01-01"  # collapse to a single date
    with pytest.raises(ValueError):
        train_baseline.time_based_split(dataset)


def test_time_based_split_approximates_requested_fraction():
    dataset = _synthetic_dataset(100)
    train_df, val_df, _ = train_baseline.time_based_split(dataset, holdout_fraction=0.15)
    val_fraction = len(val_df) / len(dataset)
    assert 0.05 < val_fraction < 0.30  # loose bound -- exact fraction depends on date-level grouping


# ---------------------------------------------------------------------------
# Regression evaluation
# ---------------------------------------------------------------------------

def test_regression_metrics_known_values():
    y_true = [100.0, 200.0, 300.0]
    y_pred = [110.0, 190.0, 300.0]
    result = train_baseline.evaluate_regression(y_true, y_pred)

    assert result["mae"] == pytest.approx((10 + 10 + 0) / 3, abs=1e-6)
    assert result["n"] == 3


def test_regression_mape_excludes_zero_actual_rows():
    y_true = [0.0, 100.0, 200.0]
    y_pred = [50.0, 110.0, 190.0]
    result = train_baseline.evaluate_regression(y_true, y_pred)

    assert result["mape_excluded_zero_actual_rows"] == 1
    assert result["mean_absolute_percentage_error"] is not None


# ---------------------------------------------------------------------------
# Classification evaluation
# ---------------------------------------------------------------------------

def test_classification_majority_baseline_reported():
    y_true = [0] * 18 + [1] * 2  # 10% positive rate
    y_pred_proba = [0.1] * 18 + [0.9] * 2
    result = train_baseline.evaluate_classification(y_true, y_pred_proba)

    assert result["majority_class_baseline"]["precision"] == 0.0
    assert result["majority_class_baseline"]["recall"] == 0.0
    assert result["precision"] == 1.0
    assert result["recall"] == 1.0


def test_classification_auc_none_when_single_class_present():
    y_true = [0, 0, 0, 0]
    y_pred_proba = [0.2, 0.3, 0.1, 0.4]
    result = train_baseline.evaluate_classification(y_true, y_pred_proba)

    assert result["roc_auc"] is None
    assert result["pr_auc"] is None
    assert result["precision"] == 0.0  # never raises despite the degenerate input


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

def test_v0_5_uses_exactly_the_deterministic_formula_inputs():
    dataset = _synthetic_dataset(40)
    train_df, val_df, _ = train_baseline.time_based_split(dataset, holdout_fraction=0.25)
    result = train_baseline.train_weighted_regression_v0_5(train_df, val_df, "actual_sales_ils")

    assert result["feature_columns"] == train_baseline.V0_5_FEATURES
    assert set(result["coefficients"].keys()) == set(train_baseline.DETERMINISTIC_COMBINATION_WEIGHTS.keys())


def test_linear_baseline_beats_naive_mean_on_learnable_signal():
    """Sanity check that the training pipeline actually learns something --
    not a strict accuracy bar, just "better than predicting the mean"."""
    dataset = _synthetic_dataset(60)
    train_df, val_df, _ = train_baseline.time_based_split(dataset, holdout_fraction=0.25)

    result = train_baseline.train_linear_baseline(train_df, val_df, "actual_sales_ils")
    model_mae = train_baseline.evaluate_regression(val_df["actual_sales_ils"], result["predictions"])["mae"]

    naive_pred = np.full(len(val_df), train_df["actual_sales_ils"].mean())
    naive_mae = train_baseline.evaluate_regression(val_df["actual_sales_ils"], naive_pred)["mae"]

    assert model_mae < naive_mae


def test_model_serialization_round_trip(tmp_path):
    import joblib

    dataset = _synthetic_dataset(40)
    train_df, val_df, _ = train_baseline.time_based_split(dataset, holdout_fraction=0.25)
    result = train_baseline.train_linear_baseline(train_df, val_df, "actual_sales_ils")

    artifact_path = tmp_path / "model.joblib"
    joblib.dump({k: v for k, v in result.items() if k != "predictions"}, artifact_path)
    loaded = joblib.load(artifact_path)

    X_val = loaded["scaler"].transform(loaded["imputer"].transform(val_df[loaded["feature_columns"]].to_numpy(dtype=float)))
    reloaded_predictions = loaded["model"].predict(X_val)

    np.testing.assert_allclose(reloaded_predictions, result["predictions"])
