"""Shadow-mode scoring interface (Step 14B).

Given the same candidate shift/team context the deterministic Planning
Engine already scores, returns BOTH the real deterministic prediction and
an ML prediction side by side, for comparison and logging only.

NOT wired into weekly_scheduling_service.py or virtual_shift_service.py --
calling this function has no effect on any real schedule recommendation.
That integration is explicitly out of scope until a future step is
approved (see docs/step14a_ml_architecture_design.md Section 12).

The deterministic side of this interface calls the REAL production
functions (virtual_shift_service._score_combination et al.), not a
reimplementation -- so "deterministic_prediction" here is guaranteed to
match what the live engine would actually compute for the same input.

The ML side loads the latest persisted model artifact (see
scripts/run_ml_pipeline.py) and computes features via the SAME
ml.features.aggregate_team_features function dataset_builder.py uses for
training -- the one deliberate difference is that inference uses each
employee's CURRENT Digital Twin fields directly (completed_shifts_total,
sales_per_hour_ils) as the "trailing" proxies, since there is no
point-in-time reconstruction concern for a prediction about right now.

This function is designed to NEVER raise. Any failure -- missing model
artifact, unknown branch, employee with no Twin, corrupt input -- is
caught and surfaced as fallback_reason with ml_prediction=None.
"""
from datetime import date as date_cls
from pathlib import Path

import joblib

from ml.config import ARTIFACTS_DIR
from ml.features import aggregate_team_features
from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.employee_repository import EmployeeRepository
from services import branch_service
from services.virtual_shift_service import (
    _branch_shift_type_stats as branch_shift_type_stats,
    _chemistry_percentile_lookup as chemistry_percentile_lookup,
    _score_combination as score_combination,
)

_model_cache = {}


def _latest_model_dir(artifacts_dir=ARTIFACTS_DIR):
    if not Path(artifacts_dir).exists():
        return None
    versions = sorted([p for p in Path(artifacts_dir).iterdir() if p.is_dir()], key=lambda p: p.name)
    return versions[-1] if versions else None


def load_latest_model(artifacts_dir=ARTIFACTS_DIR, force_reload=False):
    """Loads (and process-wide caches) the most recently trained
    linear_baseline_sales_ils model artifact. Returns None if none exists
    yet -- callers must treat that as a fallback condition, not an error.
    """
    cache_key = str(artifacts_dir)
    if not force_reload and cache_key in _model_cache:
        return _model_cache[cache_key]

    model_dir = _latest_model_dir(artifacts_dir)
    if model_dir is None:
        _model_cache[cache_key] = None
        return None

    model_path = model_dir / "models" / "linear_baseline_sales_ils.joblib"
    if not model_path.exists():
        _model_cache[cache_key] = None
        return None

    artifact = joblib.load(model_path)
    artifact["model_version"] = model_dir.name
    _model_cache[cache_key] = artifact
    return artifact


def _build_member_for_ml(employee, twin):
    return {
        "employee_id": employee["employee_id"],
        "role": employee.get("role"),
        "tenure_months": employee.get("tenure_months", 0),
        "sales_readiness_score": twin.get("sales_readiness_score"),
        "customer_service_score": twin.get("customer_service_score"),
        "reliability_score": twin.get("reliability_score"),
        "teamwork_score": twin.get("teamwork_score"),
        "initiative_score": twin.get("initiative_score"),
        "availability_score": twin.get("availability_score"),
        "retention_intent_score": twin.get("retention_intent_score"),
        "physical_readiness_score": twin.get("physical_readiness_score"),
        "overall_twin_score": twin.get("overall_twin_score"),
        "profile_confidence": twin.get("profile_confidence"),
        # Live proxies for the "trailing" training features -- there is no
        # point-in-time concern at inference time (see module docstring),
        # but there is also no stored live cash-issue-rate field on
        # DigitalTwins, so that one is left None and median-imputed by the
        # persisted imputer, exactly as an insufficient-history employee
        # would be handled during training.
        "trailing_shifts_count": twin.get("completed_shifts_total", 0),
        "trailing_sales_per_hour": twin.get("sales_per_hour_ils"),
        "trailing_cash_issue_rate": None,
    }


def _build_member_for_deterministic(employee, twin):
    return {"employee_id": employee["employee_id"], "full_name": employee.get("full_name"), "twin": twin}


def score_candidate_shift(
    branch_id, date_str, shift_type, assigned_employee_ids,
    employee_repo=None, digital_twin_repo=None, artifacts_dir=ARTIFACTS_DIR,
):
    """Returns {deterministic_prediction, ml_prediction, difference,
    model_version, fallback_reason}. Never raises.
    """
    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()

    result = {
        "deterministic_prediction": None,
        "ml_prediction": None,
        "difference": None,
        "model_version": None,
        "fallback_reason": None,
    }

    try:
        branch_id = int(branch_id)
    except (TypeError, ValueError):
        result["fallback_reason"] = f"invalid branch_id: {branch_id!r}"
        return result
    branch_cities = branch_service.get_branch_city_map()
    if branch_id not in branch_cities:
        result["fallback_reason"] = f"unknown branch_id: {branch_id}"
        return result

    try:
        target_date = date_cls.fromisoformat(str(date_str))
    except ValueError:
        result["fallback_reason"] = f"invalid date: {date_str!r}"
        return result

    if not assigned_employee_ids:
        result["fallback_reason"] = "no assigned_employee_ids provided"
        return result

    employees, twins = [], []
    for employee_id in assigned_employee_ids:
        employee = employee_repo.get(int(employee_id))
        if employee is None:
            result["fallback_reason"] = f"employee_id {employee_id} not found"
            return result
        twin = digital_twin_repo.get(int(employee_id)) or {}
        employees.append(employee)
        twins.append(twin)

    branch_city = branch_cities[branch_id]
    weekday = target_date.strftime("%A")

    try:
        chemistry_lookup = chemistry_percentile_lookup(branch_city, weekday)
        branch_stats = branch_shift_type_stats(branch_id, shift_type)

        all_twins = digital_twin_repo.list_all()
        population_avgs = {
            "sales_readiness": (sum(t.get("sales_readiness_score", 0) for t in all_twins) / len(all_twins)) if all_twins else 1.0,
            "customer_service": (sum(t.get("customer_service_score", 0) for t in all_twins) / len(all_twins)) if all_twins else 1.0,
        }

        deterministic_members = [_build_member_for_deterministic(e, t) for e, t in zip(employees, twins)]
        deterministic = score_combination(deterministic_members, chemistry_lookup, branch_stats, population_avgs, len(employees))
        result["deterministic_prediction"] = {
            "predicted_sales_ils": deterministic["predicted_sales_ils"],
            "predicted_gross_profit_ils": deterministic["predicted_gross_profit_ils"],
            "overall_score": deterministic["overall_score"],
            "operational_risk": deterministic["operational_risk"],
        }
    except Exception as exc:  # noqa: BLE001 -- shadow mode must never break on the deterministic side either
        result["fallback_reason"] = f"deterministic scoring failed: {exc}"
        return result

    artifact = load_latest_model(artifacts_dir)
    if artifact is None:
        result["fallback_reason"] = "no trained model artifact available"
        return result

    try:
        ml_members = [_build_member_for_ml(e, t) for e, t in zip(employees, twins)]
        chemistry_by_frozenset = {frozenset(pair): pct for pair, pct in chemistry_lookup.items()}
        features = aggregate_team_features(ml_members, chemistry_by_frozenset)

        feature_columns = artifact["feature_columns"]
        row = [[features.get(col, 0.0) for col in feature_columns]]
        imputed = artifact["imputer"].transform(row)
        scaled = artifact["scaler"].transform(imputed)
        predicted_sales_ils = float(artifact["model"].predict(scaled)[0])

        result["ml_prediction"] = {"predicted_sales_ils": round(predicted_sales_ils, 2)}
        result["model_version"] = artifact["model_version"]
        result["difference"] = {
            "predicted_sales_ils_delta": round(predicted_sales_ils - deterministic["predicted_sales_ils"], 2),
        }
    except Exception as exc:  # noqa: BLE001 -- ML side failing must fall back, never break shadow mode
        result["fallback_reason"] = f"ML scoring failed: {exc}"
        result["ml_prediction"] = None
        result["difference"] = None

    return result
