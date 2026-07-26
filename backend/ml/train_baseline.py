"""Baseline training + evaluation pipeline (Step 14B).

Implements exactly the 4 models Step 14B scopes in, no more:
  1. The existing deterministic formula, evaluated as a benchmark (not
     trained -- it's the live formula, reproduced faithfully).
  2. A regularized (Ridge) linear regression baseline on the full feature set.
  3. A "v0.5" regression restricted to ONLY the deterministic formula's own
     6 inputs (sales_readiness, customer_service, reliability, teamwork,
     availability, chemistry) -- learns data-driven weights for the same
     formula shape virtual_shift_service.COMBINATION_WEIGHTS hand-tunes.
  4. A regularized logistic regression classifier for cash_issue risk.

Gradient-boosted trees are explicitly NOT implemented here -- Step 14B's
own instructions reserve that for a later, separate, isolated experiment
if the baseline results justify it (see run_full_pipeline's closing
recommendation).

All splits are chronological (time_based_split), never random -- a random
split would let the model see "future" rows during training that its
features were never designed to know about, defeating the whole point of
the point-in-time reconstruction in dataset_builder.py.
"""
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    r2_score,
    recall_score,
    roc_auc_score,
    average_precision_score,
)
from sklearn.preprocessing import StandardScaler

from ml.config import HOLDOUT_FRACTION, RANDOM_STATE
from ml.features import FEATURE_COLUMNS

V0_5_FEATURES = [
    "team_avg_sales_readiness", "team_avg_customer_service", "team_avg_reliability",
    "team_avg_teamwork", "team_avg_availability", "chemistry_mean_pct",
]

# Mirrors virtual_shift_service.COMBINATION_WEIGHTS' own input names, in
# the same order, so v0.5's learned coefficients are directly comparable
# to the hand-tuned constants they're standing in for.
DETERMINISTIC_COMBINATION_WEIGHTS = {
    "team_avg_sales_readiness": 0.25,
    "team_avg_customer_service": 0.20,
    "team_avg_reliability": 0.20,
    "team_avg_teamwork": 0.15,
    "team_avg_availability": 0.10,
    "chemistry_mean_pct": 0.10,
}


# ---------------------------------------------------------------------------
# Split
# ---------------------------------------------------------------------------

def time_based_split(dataset, holdout_fraction=HOLDOUT_FRACTION):
    """Splits by a DATE threshold (the (1-holdout_fraction) quantile of
    distinct dates), not a row-count threshold -- every row for a given
    date falls entirely on one side, so no date is split across train/val.
    """
    distinct_dates = sorted(dataset["date"].unique())
    if len(distinct_dates) < 2:
        raise ValueError("Need at least 2 distinct dates to perform a time-based split")

    cutoff_index = max(1, int(len(distinct_dates) * (1 - holdout_fraction)))
    cutoff_index = min(cutoff_index, len(distinct_dates) - 1)
    split_date = distinct_dates[cutoff_index]

    train_df = dataset[dataset["date"] < split_date].reset_index(drop=True)
    val_df = dataset[dataset["date"] >= split_date].reset_index(drop=True)
    return train_df, val_df, split_date


# ---------------------------------------------------------------------------
# Deterministic benchmark (not trained -- reproduces the deployed formula)
# ---------------------------------------------------------------------------

def compute_deterministic_benchmark(dataset, employees_by_id, twins_by_id):
    """Adds a 'deterministic_predicted_sales_ils' column, computed exactly
    the way virtual_shift_service._score_combination / _branch_shift_type_
    stats do it in production today: branch+shift_type-wide averages over
    ALL available history (no time-cutoff -- that's genuinely how the
    deployed formula behaves) x headcount x (team's CURRENT avg
    sales_readiness / population's CURRENT avg sales_readiness).

    Deliberately NOT point-in-time -- see module docstring in
    dataset_builder.py for why reproducing the real (non-time-aware)
    formula, warts and all, is the correct benchmark rather than a
    hypothetical leakage-free version of a formula that isn't actually
    leakage-free in production.
    """
    hours_stats = {}
    for (branch_id, shift_type), group in dataset.groupby(["branch_id", "shift_type"]):
        hours_stats[(branch_id, shift_type)] = {
            "avg_sales_per_hour": group["actual_sales_per_hour"].mean(),
        }

    active_employees = {eid for eid, e in employees_by_id.items() if e.get("status") == "active"}
    active_twin_sales_readiness = [
        t.get("sales_readiness_score", 0) for eid, t in twins_by_id.items() if eid in active_employees
    ]
    population_avg_sales_readiness = float(np.mean(active_twin_sales_readiness)) if active_twin_sales_readiness else 0.0

    predictions = []
    for row in dataset.itertuples(index=False):
        key = (row.branch_id, row.shift_type)
        avg_sales_per_hour = hours_stats.get(key, {}).get("avg_sales_per_hour", 0.0)
        assigned_ids = [int(e) for e in row.assigned_employee_ids.split(",")]
        current_sales_readiness = [
            twins_by_id.get(eid, {}).get("sales_readiness_score") for eid in assigned_ids
        ]
        current_sales_readiness = [v for v in current_sales_readiness if v is not None]
        team_current_avg = float(np.mean(current_sales_readiness)) if current_sales_readiness else 0.0
        multiplier = (team_current_avg / population_avg_sales_readiness) if population_avg_sales_readiness else 1.0
        avg_hours_per_shift = 8.0  # matches scheduling_constraints.json's shift_hours default used elsewhere
        predicted = avg_sales_per_hour * avg_hours_per_shift * row.staffing_level * multiplier
        predictions.append(predicted)

    dataset = dataset.copy()
    dataset["deterministic_predicted_sales_ils"] = predictions
    return dataset


# ---------------------------------------------------------------------------
# Regression models
# ---------------------------------------------------------------------------

def _prepare_matrix(train_df, val_df, feature_columns):
    imputer = SimpleImputer(strategy="median")
    scaler = StandardScaler()

    X_train_raw = train_df[feature_columns].to_numpy(dtype=float)
    X_val_raw = val_df[feature_columns].to_numpy(dtype=float)

    X_train_imputed = imputer.fit_transform(X_train_raw)
    X_val_imputed = imputer.transform(X_val_raw)

    X_train = scaler.fit_transform(X_train_imputed)
    X_val = scaler.transform(X_val_imputed)
    return X_train, X_val, imputer, scaler


def train_linear_baseline(train_df, val_df, target_column, feature_columns=FEATURE_COLUMNS, alpha=1.0):
    X_train, X_val, imputer, scaler = _prepare_matrix(train_df, val_df, feature_columns)
    y_train = train_df[target_column].to_numpy(dtype=float)

    model = Ridge(alpha=alpha, random_state=RANDOM_STATE)
    model.fit(X_train, y_train)
    predictions = model.predict(X_val)

    return {
        "model": model, "imputer": imputer, "scaler": scaler,
        "feature_columns": feature_columns, "predictions": predictions,
        "coefficients": dict(zip(feature_columns, model.coef_.tolist())),
    }


def train_weighted_regression_v0_5(train_df, val_df, target_column):
    """Learns weights for EXACTLY the deterministic formula's own 6 inputs
    -- a much smaller, more auditable change than the full-feature-set
    baseline, and directly comparable to COMBINATION_WEIGHTS.
    """
    result = train_linear_baseline(train_df, val_df, target_column, feature_columns=V0_5_FEATURES, alpha=0.5)
    result["hand_tuned_weights_for_comparison"] = DETERMINISTIC_COMBINATION_WEIGHTS
    return result


def train_cash_issue_classifier(train_df, val_df, feature_columns=FEATURE_COLUMNS):
    X_train, X_val, imputer, scaler = _prepare_matrix(train_df, val_df, feature_columns)
    y_train = train_df["cash_issue"].astype(int).to_numpy()

    model = LogisticRegression(class_weight="balanced", max_iter=1000, random_state=RANDOM_STATE)
    model.fit(X_train, y_train)
    probabilities = model.predict_proba(X_val)[:, 1]

    return {
        "model": model, "imputer": imputer, "scaler": scaler,
        "feature_columns": feature_columns, "probabilities": probabilities,
    }


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

def evaluate_regression(y_true, y_pred):
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)

    nonzero_mask = y_true > 0
    mape = float(np.mean(np.abs((y_true[nonzero_mask] - y_pred[nonzero_mask]) / y_true[nonzero_mask])) * 100) if nonzero_mask.any() else None

    return {
        "mae": float(mean_absolute_error(y_true, y_pred)),
        "rmse": float(np.sqrt(mean_squared_error(y_true, y_pred))),
        "r2": float(r2_score(y_true, y_pred)) if len(y_true) > 1 else None,
        "mean_absolute_percentage_error": mape,
        "mape_excluded_zero_actual_rows": int((~nonzero_mask).sum()),
        "n": len(y_true),
    }


def evaluate_regression_grouped(dataset_val, y_true_col, y_pred_col, group_cols=("branch_city", "shift_type", "month")):
    grouped = {}
    for group_col in group_cols:
        grouped[group_col] = {
            str(name): evaluate_regression(sub[y_true_col], sub[y_pred_col])
            for name, sub in dataset_val.groupby(group_col)
        }
    return grouped


def evaluate_classification(y_true, y_pred_proba, threshold=0.5):
    y_true = np.asarray(y_true, dtype=int)
    y_pred = (np.asarray(y_pred_proba) >= threshold).astype(int)

    majority_class = int(round(y_true.mean())) if len(y_true) else 0
    majority_baseline_pred = np.full_like(y_true, majority_class)

    result = {
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=[0, 1]).tolist(),
        "positive_rate_actual": float(y_true.mean()) if len(y_true) else 0.0,
        "n": len(y_true),
        "majority_class_baseline": {
            "precision": float(precision_score(y_true, majority_baseline_pred, zero_division=0)),
            "recall": float(recall_score(y_true, majority_baseline_pred, zero_division=0)),
            "f1": float(f1_score(y_true, majority_baseline_pred, zero_division=0)),
        },
    }
    # ROC-AUC/PR-AUC are undefined with a single class present in y_true
    # (e.g. a small val slice with zero cash issues) -- report None rather
    # than raising or fabricating a number.
    if len(set(y_true.tolist())) > 1:
        result["roc_auc"] = float(roc_auc_score(y_true, y_pred_proba))
        result["pr_auc"] = float(average_precision_score(y_true, y_pred_proba))
    else:
        result["roc_auc"] = None
        result["pr_auc"] = None
    return result


def evaluate_classification_grouped(dataset_val, y_true_col, y_pred_proba, group_cols=("branch_city", "shift_type", "month")):
    dataset_val = dataset_val.copy()
    dataset_val["_pred_proba"] = y_pred_proba
    grouped = {}
    for group_col in group_cols:
        grouped[group_col] = {
            str(name): evaluate_classification(sub[y_true_col], sub["_pred_proba"])
            for name, sub in dataset_val.groupby(group_col)
        }
    return grouped
