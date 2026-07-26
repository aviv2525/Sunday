"""Read-only aggregation over Employees/DigitalTwins/ImportBatches for the
BusinessOps Command Center's Workforce Intelligence and Digital Workforce
Health dashboard sections.

Does not modify any employee, twin, onboarding, weekly-performance, or
recommendation-engine logic -- it only reads data those existing services
already produce and computes summary statistics deterministically.

Every metric here is either a direct read or a simple, documented
aggregation over real stored data. Trend metrics (improving/declining
employees, category-level health changes) are only computed for employees
who have at least one baseline_<category>_score field -- i.e. who have
been through at least one weekly-performance recalculation (Step 8).
Employees who have never been recalculated have no knowable trend and are
correctly excluded rather than assigned a fabricated 0/neutral trend.
"""
from datetime import date, datetime, timedelta, timezone

from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.employee_repository import EmployeeRepository
from repositories.import_batch_repository import ImportBatchRepository
from repositories.scoring_config_repository import ScoringConfigRepository
from services.twin_scoring import OPERATIONAL_CATEGORIES, compute_overall_score

ALL_TWIN_CATEGORIES = [
    "sales_readiness", "customer_service", "reliability", "teamwork",
    "initiative", "availability", "retention_intent", "physical_readiness",
]

ATTENTION_CONFIDENCE_THRESHOLD = 0.5
ATTENTION_RELIABILITY_THRESHOLD = 50.0
RECENT_DAYS = 7
CATEGORY_CHANGE_THRESHOLD = 3.0  # points; below this, a delta is noise, not a reportable change
TOP_N = 5
RECENT_IMPORTS_LIMIT = 5


def _parse_date_safe(value):
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _employee_baseline_overall(twin, scoring_config):
    """The twin's overall score as it would have been using only the
    preserved baseline_<category>_score values for categories that have
    one (i.e. have been recalculated at least once), and the current value
    for every other category (which, by construction, has never changed
    since it has no operational evidence -- see twin_scoring module docs).
    Reuses compute_overall_score unmodified; does not touch twin_scoring.py.
    """
    baseline_scores = {}
    for category in ALL_TWIN_CATEGORIES:
        baseline_field = f"baseline_{category}_score"
        baseline_scores[category] = twin.get(baseline_field, twin.get(f"{category}_score", 0))
    return compute_overall_score(baseline_scores, scoring_config)


def _has_recalculation_history(twin):
    return any(f"baseline_{c}_score" in twin for c in OPERATIONAL_CATEGORIES)


def get_workforce_intelligence(
    employee_repo=None, digital_twin_repo=None, import_batch_repo=None, scoring_config_repo=None,
):
    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()
    import_batch_repo = import_batch_repo or ImportBatchRepository()
    scoring_config_repo = scoring_config_repo or ScoringConfigRepository()

    employees = employee_repo.list_all()
    twins = digital_twin_repo.list_all()
    twins_by_id = {t["employee_id"]: t for t in twins}
    employees_by_id = {e["employee_id"]: e for e in employees}

    active_employees = [e for e in employees if e.get("status") == "active"]
    pending_onboarding = [e for e in employees if e.get("status") == "pending"]

    active_twins = [
        t for t in twins
        if employees_by_id.get(t["employee_id"], {}).get("status") == "active"
    ]

    # ── summary cards ──────────────────────────────────────────────────
    total_employees = len(employees)
    active_digital_twins = len(active_twins)
    average_confidence = (
        round(sum(t.get("profile_confidence", 0) for t in active_twins) / len(active_twins), 4)
        if active_twins else None
    )

    today = date.today()
    updated_this_week = [
        t for t in active_twins
        if (d := _parse_date_safe(t.get("last_updated"))) and (today - d) <= timedelta(days=RECENT_DAYS)
    ]

    requiring_attention = [
        {
            "employee_id": t["employee_id"],
            "full_name": employees_by_id.get(t["employee_id"], {}).get("full_name", "Unknown"),
            "profile_confidence": t.get("profile_confidence"),
            "reliability_score": t.get("reliability_score"),
        }
        for t in active_twins
        if t.get("profile_confidence", 1) < ATTENTION_CONFIDENCE_THRESHOLD
        or t.get("reliability_score", 100) < ATTENTION_RELIABILITY_THRESHOLD
    ]

    highest_confidence_twin = None
    lowest_confidence_twin = None
    if active_twins:
        highest = max(active_twins, key=lambda t: t.get("profile_confidence", 0))
        lowest = min(active_twins, key=lambda t: t.get("profile_confidence", 0))
        highest_confidence_twin = {
            "employee_id": highest["employee_id"],
            "full_name": employees_by_id.get(highest["employee_id"], {}).get("full_name", "Unknown"),
            "profile_confidence": highest.get("profile_confidence"),
        }
        lowest_confidence_twin = {
            "employee_id": lowest["employee_id"],
            "full_name": employees_by_id.get(lowest["employee_id"], {}).get("full_name", "Unknown"),
            "profile_confidence": lowest.get("profile_confidence"),
        }

    # ── trend metrics: only for employees with recalculation history ───
    scoring_config = scoring_config_repo.get_current()
    trending = []
    if scoring_config:
        for t in active_twins:
            if not _has_recalculation_history(t):
                continue
            baseline_overall = _employee_baseline_overall(t, scoring_config)
            current_overall = t.get("overall_twin_score", baseline_overall)
            trending.append({
                "employee_id": t["employee_id"],
                "full_name": employees_by_id.get(t["employee_id"], {}).get("full_name", "Unknown"),
                "baseline_overall_score": baseline_overall,
                "current_overall_score": current_overall,
                "delta": round(current_overall - baseline_overall, 2),
            })
    trending.sort(key=lambda x: x["delta"], reverse=True)
    top_improving = [t for t in trending if t["delta"] > 0][:TOP_N]
    top_declining = sorted([t for t in trending if t["delta"] < 0], key=lambda x: x["delta"])[:TOP_N]

    # ── Part C: category-level health changes ───────────────────────────
    category_changes = []
    for t in active_twins:
        if not _has_recalculation_history(t):
            continue
        full_name = employees_by_id.get(t["employee_id"], {}).get("full_name", "Unknown")
        for category in OPERATIONAL_CATEGORIES:
            baseline_field = f"baseline_{category}_score"
            if baseline_field not in t:
                continue
            baseline_value = t[baseline_field]
            current_value = t.get(f"{category}_score", baseline_value)
            delta = round(current_value - baseline_value, 2)
            if abs(delta) < CATEGORY_CHANGE_THRESHOLD:
                continue
            category_changes.append({
                "employee_id": t["employee_id"],
                "full_name": full_name,
                "category": category,
                "baseline_value": baseline_value,
                "current_value": current_value,
                "delta": delta,
                "direction": "improved" if delta > 0 else "declined",
            })
    category_changes.sort(key=lambda c: abs(c["delta"]), reverse=True)

    # ── recent weekly imports ───────────────────────────────────────────
    recent_imports = import_batch_repo.list_all()[:RECENT_IMPORTS_LIMIT]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": {
            "total_employees": total_employees,
            "active_digital_twins": active_digital_twins,
            "average_twin_confidence": average_confidence,
            "employees_updated_this_week": len(updated_this_week),
            "employees_requiring_attention": len(requiring_attention),
            "employees_pending_onboarding": len(pending_onboarding),
        },
        "requiring_attention": requiring_attention[:TOP_N],
        "highest_confidence_twin": highest_confidence_twin,
        "lowest_confidence_twin": lowest_confidence_twin,
        "top_improving_employees": top_improving,
        "declining_employees": top_declining,
        "category_health_changes": category_changes[:TOP_N * 2],
        "recent_weekly_imports": recent_imports,
        "trend_data_available": bool(trending),
    }
