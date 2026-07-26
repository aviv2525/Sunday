"""Step 14B pipeline runner: builds the historical training dataset, trains
the 3 in-scope baseline models (Ridge full-feature, Ridge v0.5 weighted
regression, Logistic classifier), evaluates all of them plus the
deterministic benchmark on a chronological holdout, and persists every
artifact required by Step 14B (dataset, feature schema, preprocessing
config, models, metadata, evaluation metrics).

Does NOT touch weekly_scheduling_service.py / virtual_shift_service.py --
this only produces artifacts for scripts/verify_ml_pipeline.py-style
inspection and for ml.scoring_interface's shadow-mode use.

Usage:
    cd backend && python scripts/run_ml_pipeline.py
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib  # noqa: E402
import pandas as pd  # noqa: E402

from ml import train_baseline  # noqa: E402
from ml.config import ARTIFACTS_DIR, HOLDOUT_FRACTION, RANDOM_STATE, SOURCE_DATA_DIR  # noqa: E402
from ml.dataset_builder import build_dataset  # noqa: E402
from ml.features import FEATURE_COLUMNS  # noqa: E402
from repositories.digital_twin_repository import DigitalTwinRepository  # noqa: E402
from repositories.employee_repository import EmployeeRepository  # noqa: E402


def log(msg):
    print(msg, flush=True)


def main():
    dataset_version = f"v1_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    version_dir = ARTIFACTS_DIR / dataset_version
    (version_dir / "models").mkdir(parents=True, exist_ok=True)

    log(f"=== Step 14B pipeline run: {dataset_version} ===")

    log("\n--- Building historical dataset ---")
    dataset, build_report = build_dataset(data_dir=SOURCE_DATA_DIR)
    log(f"  rows built: {build_report['rows_built']} (from {build_report['distinct_shifts_in_source']} distinct historical shifts)")
    log(f"  date range: {build_report['date_range']}")
    log(f"  dropped (missing employee metadata): {build_report['dropped_missing_employee_metadata']}")
    log(f"  dropped (no sales data): {build_report['dropped_no_sales_data']}")

    employee_repo = EmployeeRepository()
    digital_twin_repo = DigitalTwinRepository()
    employees_by_id = {e["employee_id"]: e for e in employee_repo.list_all()}
    twins_by_id = {t["employee_id"]: t for t in digital_twin_repo.list_all()}

    log("\n--- Computing deterministic benchmark (faithful reproduction of the deployed formula) ---")
    dataset = train_baseline.compute_deterministic_benchmark(dataset, employees_by_id, twins_by_id)

    log("\n--- Time-based split ---")
    train_df, val_df, split_date = train_baseline.time_based_split(dataset, HOLDOUT_FRACTION)
    log(f"  split date: {split_date} | train rows: {len(train_df)} | val rows: {len(val_df)}")

    results = {"dataset_version": dataset_version, "split_date": split_date, "train_rows": len(train_df), "val_rows": len(val_df)}

    # --- Deterministic benchmark evaluation ---
    log("\n--- Evaluating: deterministic benchmark ---")
    det_eval = train_baseline.evaluate_regression(val_df["actual_sales_ils"], val_df["deterministic_predicted_sales_ils"])
    det_eval_grouped = train_baseline.evaluate_regression_grouped(val_df, "actual_sales_ils", "deterministic_predicted_sales_ils")
    log(f"  MAE={det_eval['mae']:.2f} RMSE={det_eval['rmse']:.2f} R2={det_eval['r2']}")
    results["deterministic_benchmark"] = {"overall": det_eval, "by_group": det_eval_grouped}

    # --- Ridge full-feature baseline (target: actual_sales_ils) ---
    log("\n--- Training: linear (Ridge) baseline, target=actual_sales_ils ---")
    linear_result = train_baseline.train_linear_baseline(train_df, val_df, "actual_sales_ils")
    linear_eval = train_baseline.evaluate_regression(val_df["actual_sales_ils"], linear_result["predictions"])
    val_df_with_pred = val_df.copy()
    val_df_with_pred["_linear_pred"] = linear_result["predictions"]
    linear_eval_grouped = train_baseline.evaluate_regression_grouped(val_df_with_pred, "actual_sales_ils", "_linear_pred")
    log(f"  MAE={linear_eval['mae']:.2f} RMSE={linear_eval['rmse']:.2f} R2={linear_eval['r2']}")
    results["linear_baseline_sales_ils"] = {"overall": linear_eval, "by_group": linear_eval_grouped}
    joblib.dump(
        {k: v for k, v in linear_result.items() if k != "predictions"},
        version_dir / "models" / "linear_baseline_sales_ils.joblib",
    )

    # --- Ridge full-feature baseline (target: actual_sales_per_hour, secondary) ---
    log("\n--- Training: linear (Ridge) baseline, target=actual_sales_per_hour (secondary) ---")
    linear_sph_result = train_baseline.train_linear_baseline(train_df, val_df, "actual_sales_per_hour")
    linear_sph_eval = train_baseline.evaluate_regression(val_df["actual_sales_per_hour"], linear_sph_result["predictions"])
    log(f"  MAE={linear_sph_eval['mae']:.2f} RMSE={linear_sph_eval['rmse']:.2f} R2={linear_sph_eval['r2']}")
    results["linear_baseline_sales_per_hour"] = {"overall": linear_sph_eval}
    joblib.dump(
        {k: v for k, v in linear_sph_result.items() if k != "predictions"},
        version_dir / "models" / "linear_baseline_sales_per_hour.joblib",
    )

    # --- v0.5 weighted regression (learns COMBINATION_WEIGHTS-shaped weights) ---
    log("\n--- Training: v0.5 weighted regression (same inputs as COMBINATION_WEIGHTS) ---")
    v0_5_result = train_baseline.train_weighted_regression_v0_5(train_df, val_df, "actual_sales_ils")
    v0_5_eval = train_baseline.evaluate_regression(val_df["actual_sales_ils"], v0_5_result["predictions"])
    log(f"  MAE={v0_5_eval['mae']:.2f} RMSE={v0_5_eval['rmse']:.2f} R2={v0_5_eval['r2']}")
    log(f"  learned coefficients: {v0_5_result['coefficients']}")
    log(f"  hand-tuned COMBINATION_WEIGHTS for comparison: {v0_5_result['hand_tuned_weights_for_comparison']}")
    results["v0_5_weighted_regression"] = {
        "overall": v0_5_eval,
        "learned_coefficients": v0_5_result["coefficients"],
        "hand_tuned_weights_for_comparison": v0_5_result["hand_tuned_weights_for_comparison"],
    }
    joblib.dump(
        {k: v for k, v in v0_5_result.items() if k != "predictions"},
        version_dir / "models" / "v0_5_weighted_regression.joblib",
    )

    # --- Cash issue classifier ---
    log("\n--- Training: cash_issue classifier (Logistic Regression, class_weight=balanced) ---")
    clf_result = train_baseline.train_cash_issue_classifier(train_df, val_df)
    clf_eval = train_baseline.evaluate_classification(val_df["cash_issue"], clf_result["probabilities"])
    val_df_with_proba = val_df.copy()
    clf_eval_grouped = train_baseline.evaluate_classification_grouped(val_df_with_proba, "cash_issue", clf_result["probabilities"])
    log(f"  precision={clf_eval['precision']:.3f} recall={clf_eval['recall']:.3f} f1={clf_eval['f1']:.3f} "
        f"roc_auc={clf_eval['roc_auc']} pr_auc={clf_eval['pr_auc']}")
    log(f"  actual positive rate (val): {clf_eval['positive_rate_actual']:.3f}")
    log(f"  majority-class baseline: {clf_eval['majority_class_baseline']}")
    results["cash_issue_classifier"] = {"overall": clf_eval, "by_group": clf_eval_grouped}
    joblib.dump(
        {k: v for k, v in clf_result.items() if k != "probabilities"},
        version_dir / "models" / "cash_issue_classifier.joblib",
    )

    # --- Persist dataset, schema, metadata ---
    log("\n--- Persisting artifacts ---")
    dataset.to_csv(version_dir / "training_dataset.csv", index=False)
    log(f"  training_dataset.csv: {len(dataset)} rows")

    feature_schema = {
        "feature_columns": FEATURE_COLUMNS,
        "v0_5_features": train_baseline.V0_5_FEATURES,
        "label_columns": ["actual_sales_ils", "actual_gross_profit_ils", "actual_sales_per_hour", "cash_issue"],
        "context_columns": ["shift_id", "date", "branch_id", "branch_city", "shift_type", "weekday", "month", "assigned_employee_ids"],
    }
    with open(version_dir / "feature_schema.json", "w", encoding="utf-8") as f:
        json.dump(feature_schema, f, indent=2)

    preprocessing_config = {
        "imputation_strategy": "median, fit on train split only",
        "scaling": "StandardScaler, fit on train split only",
        "holdout_fraction": HOLDOUT_FRACTION,
        "split_date": split_date,
        "random_state": RANDOM_STATE,
    }
    with open(version_dir / "preprocessing_config.json", "w", encoding="utf-8") as f:
        json.dump(preprocessing_config, f, indent=2)

    metadata = {
        "dataset_version": dataset_version,
        "training_timestamp": datetime.now(timezone.utc).isoformat(),
        "source_file_hashes": build_report["source_file_hashes"],
        "source_data_dir": build_report["source_data_dir"],
        "build_report": build_report,
        "feature_list": FEATURE_COLUMNS,
        "model_versions": {
            "linear_baseline_sales_ils": dataset_version,
            "linear_baseline_sales_per_hour": dataset_version,
            "v0_5_weighted_regression": dataset_version,
            "cash_issue_classifier": dataset_version,
            "deterministic_benchmark": "deterministic_v1",
        },
    }
    with open(version_dir / "metadata.json", "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)

    with open(version_dir / "evaluation_metrics.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, default=str)

    log(f"\nAll artifacts written to: {version_dir}")
    log("\n=== Done ===")
    return version_dir, results


if __name__ == "__main__":
    main()
