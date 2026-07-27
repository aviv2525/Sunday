"""Weekly Scheduling Engine (Step 12, objective function rewritten per the
System Design Document): builds several complete, publishable weekly work
schedules for one branch, scored against exactly 2 required alternatives --
Optimal Balanced and Financial Balanced -- each a weighted blend of 5
dimension scores (gross_profit, chemistry, reliability, workforce_balance,
workload_safety) defined in config/objective_weights.json.

No LLM or ML involvement -- every score is a documented deterministic
formula. Chemistry/reliability reuse virtual_shift_service's existing
percentile-lookup and twin-score primitives; gross profit reuses its
historical branch/shift-type sales stats; workload safety reuses the
Virtual Shift Simulation's burnout formula -- so all three engines stay
consistent rather than each inventing an equivalent metric.

Data sources, and why:
- Availability: DynamoDB WeeklyShiftSubmissions, scoped to ONE confirmed
  ShiftSubmissionBatches batch (not "any confirmed batch" the way the
  single-shift engine reads -- a weekly scheduling cycle is explicitly tied
  to one batch, see WeeklySchedulingCycleRepository).
- Employee identity/status, Digital Twin scores: DynamoDB, as elsewhere.
- Staffing requirements: no such data exists anywhere in the project (see
  backend/config/staffing_requirements.json's own docstring) -- defaults are
  the historical average headcount per branch+shift_type from shifts.csv,
  computed once and documented, not invented at request time. Callers may
  override per-request via the optional "staffing_requirements" field.
- Chemistry + branch/shift sales history: shifts.csv/sales.csv via
  business_analysis_tools, exactly as virtual_shift_service uses them.

Assignment algorithm (per schedule alternative):
  For each of the week's 7 dates x 2 shift types (14 shift-slots, processed
  chronologically), rank the eligible-and-still-available candidate pool by
  a 3-dimension greedy proxy (gross-profit proxy, chemistry, reliability --
  workforce_balance/workload_safety are whole-week properties with no
  meaningful per-candidate equivalent, so a fairness penalty stands in for
  both during greedy building), and assign the top `required_employee_count`
  candidates. This is a greedy per-slot approximation, not a full
  combinatorial search -- a 7x2-slot week has far too large a search space
  for the brute-force approach virtual_shift_service uses for a single
  shift. The reported overall_schedule_score is the TRUE 5-dimension
  weighted sum computed once over the finished week, not this per-slot
  proxy -- the proxy only guides which candidates the greedy pass picks.
"""
import csv
import io
import json
import statistics
from datetime import date, timedelta
from pathlib import Path

from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.employee_repository import EmployeeRepository
from repositories.shift_submission_batch_repository import ShiftSubmissionBatchRepository
from repositories.sequence_repository import SequenceRepository
from repositories.weekly_schedule_recommendation_repository import WeeklyScheduleRecommendationRepository
from repositories.weekly_scheduling_cycle_repository import WeeklySchedulingCycleRepository
from repositories.weekly_shift_submission_repository import WeeklyShiftSubmissionRepository
from services import branch_service
from services.virtual_shift_service import (
    COMBINATION_WEIGHTS,
    VALID_SHIFT_TYPES,
    _branch_shift_type_stats as branch_shift_type_stats,
    _chemistry_percentile_lookup as chemistry_percentile_lookup,
    _clamp as clamp,
    _combo_chemistry as combo_chemistry,
    _compute_burnout as compute_burnout,
)

ENGINE_VERSION = "2.0"

STAFFING_CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "staffing_requirements.json"
CONSTRAINTS_CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "scheduling_constraints.json"
OBJECTIVE_WEIGHTS_CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "objective_weights.json"

_staffing_config_cache = None
_constraints_config_cache = None
_objective_weights_cache = None

# The System Design Document requires exactly these 2 alternatives -- not a
# caller choice (the old num_alternatives request field is gone).
OBJECTIVES = [
    ("Optimal Balanced", "optimal_balanced"),
    ("Financial Balanced", "financial_balanced"),
]

# Hard ceiling on headcount per shift (System Design Document: "Maximum 4
# employees per shift"). staffing_requirements.json's defaults are already
# <= 4; this only bounds the per-request "staffing_requirements" override.
MAX_REQUIRED_EMPLOYEES = 4

REQUIRED_ROLE_PER_COMPLETE_SHIFT = "shift_manager"

# How much a candidate's ranking priority drops per shift already assigned
# to them this week, during the greedy per-slot pass. Optimal Balanced
# applies the full penalty (fairness matters as much as quality, and stands
# in for the workforce_balance/workload_safety dimensions this per-slot
# proxy can't otherwise represent); Financial Balanced applies half, so it
# still meaningfully differs from the balanced schedule without becoming
# indifferent to overload.
FAIRNESS_PENALTY_PER_ASSIGNED_SHIFT = {
    "optimal_balanced": 2.0,
    "financial_balanced": 1.0,
}

LOW_RELIABILITY_THRESHOLD = 50.0
LOW_CONFIDENCE_THRESHOLD = 0.5
UNDER_ASSIGNED_RATIO = 0.5

TWIN_SNAPSHOT_FIELDS = [
    "sales_readiness_score", "customer_service_score", "reliability_score",
    "teamwork_score", "availability_score", "profile_confidence",
    "overall_twin_score", "twin_version",
]


class WeeklySchedulingValidationError(Exception):
    def __init__(self, errors):
        self.errors = errors if isinstance(errors, list) else [errors]
        super().__init__("; ".join(str(e) for e in self.errors))


class WeeklySchedulingNotFoundError(Exception):
    pass


class WeeklySchedulingConflictError(Exception):
    pass


def _load_staffing_config():
    global _staffing_config_cache
    if _staffing_config_cache is None:
        with open(STAFFING_CONFIG_PATH, encoding="utf-8") as f:
            _staffing_config_cache = json.load(f)
    return _staffing_config_cache


def _load_scheduling_constraints():
    global _constraints_config_cache
    if _constraints_config_cache is None:
        with open(CONSTRAINTS_CONFIG_PATH, encoding="utf-8") as f:
            _constraints_config_cache = json.load(f)
    return _constraints_config_cache


def _load_objective_weights():
    global _objective_weights_cache
    if _objective_weights_cache is None:
        with open(OBJECTIVE_WEIGHTS_CONFIG_PATH, encoding="utf-8") as f:
            _objective_weights_cache = json.load(f)
    return _objective_weights_cache


def _required_count_for(branch_id, weekday, shift_type, override=None):
    """Required headcount for one (branch, weekday, shift_type) slot, or
    None if the branch has no shift at all for that slot (e.g. closed that
    day/shift -- see config/staffing_requirements.json's per-weekday shape).

    A branch's config entry is either the legacy flat shape
    ({"Morning": N, "Evening": N}, same requirement every day) or a
    per-weekday shape ({"Sunday": {...}, ..., "Friday": {"Morning": N}} --
    a weekday dict that omits a shift_type means no shift exists then).
    `override` is the optional flat per-request {shift_type: count} body:
    it replaces the default count for that shift_type on days the branch
    already has a shift, but can never invent one on a day it's closed.
    """
    defaults = _load_staffing_config()["default_required_employee_count"].get(str(branch_id))
    if defaults is None:
        default_count = 3  # branch missing from config entirely -- historical fallback
    elif "Morning" in defaults or "Evening" in defaults:
        default_count = defaults.get(shift_type, 3)  # legacy flat shape: same every day
    else:
        default_count = defaults.get(weekday, {}).get(shift_type)  # per-weekday shape

    if default_count is None:
        return None
    if override and shift_type in override:
        return int(override[shift_type])
    return default_count


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_generate_request(data):
    errors = []
    data = data or {}
    branch_cities = branch_service.get_branch_city_map()

    submission_batch_id = str(data.get("submission_batch_id") or "").strip()
    if not submission_batch_id:
        errors.append("submission_batch_id is required")

    branch_id = data.get("branch_id")
    try:
        branch_id = int(branch_id)
        if branch_id not in branch_cities:
            errors.append(f"branch_id {branch_id} does not exist")
    except (TypeError, ValueError):
        errors.append("branch_id must be an integer")
        branch_id = None

    staffing_override = data.get("staffing_requirements")
    if staffing_override is not None:
        if not isinstance(staffing_override, dict):
            errors.append("staffing_requirements must be an object mapping shift_type -> headcount")
        else:
            for shift_type, count in staffing_override.items():
                if shift_type not in VALID_SHIFT_TYPES:
                    errors.append(f"staffing_requirements key {shift_type!r} must be one of {VALID_SHIFT_TYPES}")
                    continue
                try:
                    count = int(count)
                    if count < 1:
                        errors.append(f"staffing_requirements[{shift_type}] must be >= 1")
                    elif count > MAX_REQUIRED_EMPLOYEES:
                        errors.append(f"staffing_requirements[{shift_type}] must be <= {MAX_REQUIRED_EMPLOYEES}")
                except (TypeError, ValueError):
                    errors.append(f"staffing_requirements[{shift_type}] must be an integer")

    if errors:
        raise WeeklySchedulingValidationError(errors)

    return {
        "submission_batch_id": submission_batch_id,
        "branch_id": branch_id,
        "branch_city": branch_cities[branch_id],
        "staffing_override": staffing_override,
    }


# ---------------------------------------------------------------------------
# Eligibility
# ---------------------------------------------------------------------------

def _submissions_for_batch(batch_id, submission_repo):
    return [s for s in submission_repo.list_all() if s.get("batch_id") == batch_id]


def _available_shift_types_by_employee_date(submissions):
    """dict[(employee_id, date_str)] -> set of shift_types the employee
    submitted available=true for. Used to allow a same-day double shift
    only when the employee explicitly submitted availability for every
    shift type they'd be assigned that day.
    """
    result = {}
    for s in submissions:
        if not s.get("available"):
            continue
        key = (s["employee_id"], s["date"])
        result.setdefault(key, set()).add(s["shift_type"])
    return result


def _eligible_pool(date_str, shift_type, branch_id, submissions, employees_by_id, twins_by_id):
    """Employees who submitted available=true for this exact date+shift
    within THIS batch, are active, belong to the requested branch, and have
    a Digital Twin. Returns [{employee_id, full_name, role, twin}].
    """
    pool = []
    for s in submissions:
        if s.get("date") != date_str or s.get("shift_type") != shift_type or not s.get("available"):
            continue
        employee = employees_by_id.get(s["employee_id"])
        if employee is None or employee.get("status") != "active" or employee.get("branch_id") != branch_id:
            continue
        twin = twins_by_id.get(s["employee_id"])
        if twin is None:
            continue
        pool.append({
            "employee_id": s["employee_id"],
            "full_name": employee["full_name"],
            "role": employee.get("role"),
            "twin": twin,
        })
    return pool


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def _dimension_scores_for_candidate(candidate, picked_so_far, chemistry_lookup, population_avgs):
    """Per-candidate approximation of 3 of the 5 whole-schedule dimensions
    (gross_profit, chemistry, reliability), used only to rank candidates
    during greedy building. workforce_balance/workload_safety have no
    meaningful per-candidate equivalent -- see FAIRNESS_PENALTY_PER_ASSIGNED_SHIFT.
    """
    twin = candidate["twin"]
    sales = twin.get("sales_readiness_score", 0) or 0
    service = twin.get("customer_service_score", 0) or 0
    reliability = twin.get("reliability_score", 0) or 0
    chemistry = combo_chemistry(picked_so_far + [candidate], chemistry_lookup) if picked_so_far else 100.0

    sales_component = (
        clamp(50 + (sales / population_avgs["sales_readiness"] - 1) * 50)
        if population_avgs.get("sales_readiness") else 50.0
    )
    service_component = (
        clamp(50 + (service / population_avgs["customer_service"] - 1) * 50)
        if population_avgs.get("customer_service") else 50.0
    )
    gross_profit_proxy = 0.5 * sales_component + 0.5 * service_component

    return {"gross_profit": gross_profit_proxy, "chemistry": chemistry, "reliability": reliability}


def _candidate_priority(candidate, weights, fairness_penalty_rate, assigned_counts, picked_so_far, chemistry_lookup, population_avgs):
    dims = _dimension_scores_for_candidate(candidate, picked_so_far, chemistry_lookup, population_avgs)
    base = (
        dims["gross_profit"] * weights["gross_profit"]
        + dims["chemistry"] * weights["chemistry"]
        + dims["reliability"] * weights["reliability"]
    )
    fairness_penalty = fairness_penalty_rate * assigned_counts.get(candidate["employee_id"], 0)
    return base - fairness_penalty


def _assign_shift(pool, required_count, weights, fairness_penalty_rate, assigned_counts, chemistry_lookup, population_avgs):
    """Greedily pick up to required_count candidates, re-scoring after each
    pick so chemistry-with-teammates and the fairness penalty reflect the
    team as it's built up. Deterministic: ties broken by employee_id.

    Reserves the first seat for a REQUIRED_ROLE_PER_COMPLETE_SHIFT ("Shift
    Manager") candidate when the eligible pool has one, so a fully-staffed
    shift satisfies the "at least one Shift Manager per complete shift"
    hard constraint by construction rather than by chance ranking. If no
    Shift Manager is eligible, all required_count seats fill normally --
    the shift is still built (not blocked) and flagged separately, see
    _build_shift.
    """
    remaining = list(pool)
    picked = []

    if required_count > 0:
        managers = [c for c in remaining if c["role"] == REQUIRED_ROLE_PER_COMPLETE_SHIFT]
        if managers:
            managers.sort(
                key=lambda c: (
                    -_candidate_priority(c, weights, fairness_penalty_rate, assigned_counts, picked, chemistry_lookup, population_avgs),
                    c["employee_id"],
                )
            )
            chosen = managers[0]
            picked.append(chosen)
            remaining.remove(chosen)

    while remaining and len(picked) < required_count:
        remaining.sort(
            key=lambda c: (
                -_candidate_priority(c, weights, fairness_penalty_rate, assigned_counts, picked, chemistry_lookup, population_avgs),
                c["employee_id"],
            )
        )
        chosen = remaining.pop(0)
        picked.append(chosen)
    return picked


def _avg(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else 0.0


def _closed_shift(week_date, shift_type, branch_id):
    """A shift slot the branch has no shift for at all (e.g. closed that
    day/shift) -- distinct from "unfilled" (a real shift with zero
    eligible/assigned staff). required_employee_count=0 so it's naturally
    excluded from coverage/unfilled/gross-profit totals; staffing_status
    "closed" so the UI can show it distinctly from a genuine staffing gap.
    """
    return {
        "date": week_date.isoformat(),
        "day_of_week": week_date.strftime("%A"),
        "shift_type": shift_type,
        "branch_id": branch_id,
        "required_employee_count": 0,
        "assigned_employees": [],
        "team_score": 0.0,
        "chemistry_score": 0.0,
        "reliability_score": 0.0,
        "sales_readiness_score": 0.0,
        "service_score": 0.0,
        "risk_flags": [],
        "staffing_status": "closed",
    }


def _build_shift(
    week_date, shift_type, branch_id, required_count, pool, weights, fairness_penalty_rate,
    assigned_counts, assigned_dates, chemistry_lookup, constraints, available_shift_types, population_avgs,
):
    date_str = week_date.isoformat()
    max_per_week = constraints["max_shifts_per_week"]
    max_per_day = constraints["max_shifts_per_day"]

    # A double shift (both Morning and Evening the same date) is allowed
    # only up to how many shift types this employee submitted available=true
    # for that date -- so a single-availability submission still caps them
    # at one shift/day, while a both-shifts submission allows two.
    available_now = [
        c for c in pool
        if assigned_dates.get(c["employee_id"], {}).get(date_str, 0)
           < min(len(available_shift_types.get((c["employee_id"], date_str), set())), max_per_day)
        and assigned_counts.get(c["employee_id"], 0) < max_per_week
    ]

    picked = _assign_shift(
        available_now, required_count, weights, fairness_penalty_rate, assigned_counts, chemistry_lookup, population_avgs,
    )

    for c in picked:
        assigned_counts[c["employee_id"]] = assigned_counts.get(c["employee_id"], 0) + 1
        per_date = assigned_dates.setdefault(c["employee_id"], {})
        per_date[date_str] = per_date.get(date_str, 0) + 1

    avg_sales = round(_avg([c["twin"].get("sales_readiness_score") for c in picked]), 2)
    avg_service = round(_avg([c["twin"].get("customer_service_score") for c in picked]), 2)
    avg_reliability = round(_avg([c["twin"].get("reliability_score") for c in picked]), 2)
    avg_teamwork = round(_avg([c["twin"].get("teamwork_score") for c in picked]), 2)
    avg_availability = round(_avg([c["twin"].get("availability_score") for c in picked]), 2)
    avg_confidence = round(_avg([c["twin"].get("profile_confidence") for c in picked]), 4)
    chemistry_score = round(combo_chemistry(picked, chemistry_lookup), 2) if picked else 0.0

    team_score = round(
        avg_sales * COMBINATION_WEIGHTS["sales_readiness"]
        + avg_service * COMBINATION_WEIGHTS["customer_service"]
        + avg_reliability * COMBINATION_WEIGHTS["reliability"]
        + avg_teamwork * COMBINATION_WEIGHTS["teamwork"]
        + avg_availability * COMBINATION_WEIGHTS["availability_fit"]
        + chemistry_score * COMBINATION_WEIGHTS["chemistry"],
        2,
    ) if picked else 0.0

    risk_flags = []
    if not picked:
        risk_flags.append("unfilled")
        if not pool:
            risk_flags.append("no_submissions")
    elif len(picked) < required_count:
        risk_flags.append("understaffed")
    elif required_count > 0 and not any(c["role"] == REQUIRED_ROLE_PER_COMPLETE_SHIFT for c in picked):
        risk_flags.append("missing_shift_manager")
    if picked and avg_reliability < LOW_RELIABILITY_THRESHOLD:
        risk_flags.append("low_reliability")
    if picked and avg_confidence < LOW_CONFIDENCE_THRESHOLD:
        risk_flags.append("low_confidence")

    staffing_status = "full" if len(picked) >= required_count else ("unfilled" if not picked else "understaffed")

    assigned_employees = [
        {
            "employee_id": c["employee_id"],
            "full_name": c["full_name"],
            "role": c["role"],
            "twin_snapshot": {field: c["twin"].get(field) for field in TWIN_SNAPSHOT_FIELDS},
        }
        for c in picked
    ]

    return {
        "date": date_str,
        "day_of_week": week_date.strftime("%A"),
        "shift_type": shift_type,
        "branch_id": branch_id,
        "required_employee_count": required_count,
        "assigned_employees": assigned_employees,
        "team_score": team_score,
        "chemistry_score": chemistry_score,
        "reliability_score": avg_reliability,
        "sales_readiness_score": avg_sales,
        "service_score": avg_service,
        "risk_flags": risk_flags,
        "staffing_status": staffing_status,
    }


def _build_schedule(
    label, objective, week_dates, branch_id, branch_city, staffing_override,
    submissions, employees_by_id, twins_by_id, chemistry_lookups, constraints,
    branch_stats, population_avgs, objective_weights_config, baseline_weekly_gross_profit_ils,
):
    weights = objective_weights_config["alternatives"][objective]["weights"]
    fairness_penalty_rate = FAIRNESS_PENALTY_PER_ASSIGNED_SHIFT[objective]

    assigned_counts = {}
    assigned_dates = {}
    shifts = []
    available_shift_types = _available_shift_types_by_employee_date(submissions)

    for week_date in week_dates:
        weekday = week_date.strftime("%A")
        chemistry_lookup = chemistry_lookups.get(weekday, {})
        for shift_type in VALID_SHIFT_TYPES:
            date_str = week_date.isoformat()
            required_count = _required_count_for(branch_id, weekday, shift_type, staffing_override)
            if required_count is None:
                shifts.append(_closed_shift(week_date, shift_type, branch_id))
                continue
            pool = _eligible_pool(date_str, shift_type, branch_id, submissions, employees_by_id, twins_by_id)
            shift = _build_shift(
                week_date, shift_type, branch_id, required_count, pool, weights, fairness_penalty_rate,
                assigned_counts, assigned_dates, chemistry_lookup, constraints, available_shift_types, population_avgs,
            )
            shifts.append(shift)

    unfilled_shifts = [
        {
            "date": s["date"], "day_of_week": s["day_of_week"], "shift_type": s["shift_type"],
            "required_employee_count": s["required_employee_count"],
            "assigned_count": len(s["assigned_employees"]),
            "gap": s["required_employee_count"] - len(s["assigned_employees"]),
        }
        for s in shifts if len(s["assigned_employees"]) < s["required_employee_count"]
    ]

    total_required = sum(s["required_employee_count"] for s in shifts)
    total_completed = sum(len(s["assigned_employees"]) for s in shifts)
    coverage_percentage = round(total_completed / total_required * 100, 1) if total_required else 0.0

    avg_operational_risk = round(
        _avg([100 - s["reliability_score"] for s in shifts if s["assigned_employees"]]), 2
    )
    understaffed_count = sum(1 for s in shifts if s["staffing_status"] == "understaffed")
    unfilled_count = sum(1 for s in shifts if s["staffing_status"] == "unfilled")

    # Predicted weekly sales, grounded in this branch's real historical
    # sales-per-hour (shifts.csv/sales.csv, via virtual_shift_service's
    # existing _branch_shift_type_stats), scaled by each shift's assigned
    # team's sales_readiness relative to the population average -- the same
    # multiplier approach virtual_shift_service uses for a single shift,
    # summed across the week's 14 shifts.
    predicted_weekly_sales_ils = 0.0
    for s in shifts:
        if not s["assigned_employees"]:
            continue
        stats = branch_stats[s["shift_type"]]
        multiplier = (s["sales_readiness_score"] / population_avgs["sales_readiness"]) if population_avgs["sales_readiness"] else 1.0
        predicted_weekly_sales_ils += stats["avg_sales_per_hour"] * stats["avg_hours_per_shift"] * len(s["assigned_employees"]) * multiplier
    predicted_weekly_sales_ils = round(predicted_weekly_sales_ils, 2)

    # Predicted weekly GROSS PROFIT (distinct from predicted_weekly_sales_ils
    # above -- this applies branch_stats' avg_margin and a service-quality
    # multiplier too, exactly as virtual_shift_service._score_combination's
    # single-shift predicted_gross_profit does). This is the "gross_profit"
    # dimension's raw basis, normalized to 0-100 below.
    predicted_weekly_gross_profit_ils = 0.0
    for s in shifts:
        if not s["assigned_employees"]:
            continue
        stats = branch_stats[s["shift_type"]]
        sales_multiplier = (s["sales_readiness_score"] / population_avgs["sales_readiness"]) if population_avgs["sales_readiness"] else 1.0
        service_multiplier = (s["service_score"] / population_avgs["customer_service"]) if population_avgs["customer_service"] else 1.0
        predicted_shift_sales = stats["avg_sales_per_hour"] * stats["avg_hours_per_shift"] * len(s["assigned_employees"]) * sales_multiplier
        predicted_weekly_gross_profit_ils += predicted_shift_sales * stats["avg_margin"] * service_multiplier
    predicted_weekly_gross_profit_ils = round(predicted_weekly_gross_profit_ils, 2)

    gross_profit_ratio = (
        predicted_weekly_gross_profit_ils / baseline_weekly_gross_profit_ils
    ) if baseline_weekly_gross_profit_ils else 1.0
    gross_profit_score = round(clamp(50 + (gross_profit_ratio - 1) * 50), 2)

    # Chemistry/reliability dimensions: coverage-weighted average of each
    # shift's already-computed score (shifts with more assigned employees
    # count proportionally more), reusing existing per-shift values -- no
    # new formula.
    if total_completed:
        chemistry_score_week = round(
            sum(s["chemistry_score"] * len(s["assigned_employees"]) for s in shifts if s["assigned_employees"])
            / total_completed, 2,
        )
        reliability_score_week = round(
            sum(s["reliability_score"] * len(s["assigned_employees"]) for s in shifts if s["assigned_employees"])
            / total_completed, 2,
        )
    else:
        chemistry_score_week = 0.0
        reliability_score_week = 0.0

    # Workload Safety dimension: reuses the Virtual Shift Simulation's
    # burnout formula (60% shift-load-vs-cap + 40% consecutive-day streak),
    # applied to this schedule's own finished assignment pattern.
    burnout_input = [
        {
            "date": s["date"],
            "assignments": [{"employee_id": e["employee_id"], "employee_name": e["full_name"]} for e in s["assigned_employees"]],
        }
        for s in shifts
    ]
    burnout_by_employee = compute_burnout(burnout_input, constraints)
    avg_burnout = _avg([b["burnout_score"] for b in burnout_by_employee.values()]) if burnout_by_employee else 0.0
    workload_safety_score = round(clamp(100 - avg_burnout), 2)

    # ── fairness / workload summary, Part F ─────────────────────────────
    week_start_str = week_dates[0].isoformat()
    week_end_str = week_dates[-1].isoformat()
    weekend_days = set(constraints["weekend_days"])
    shift_hours = constraints["shift_hours"]

    requested_by_employee = {}
    for s in submissions:
        if s.get("available") and week_start_str <= s.get("date", "") <= week_end_str:
            requested_by_employee[s["employee_id"]] = requested_by_employee.get(s["employee_id"], 0) + 1

    workload_by_employee = {eid: {
        "employee_id": eid,
        "full_name": employees_by_id.get(eid, {}).get("full_name", "Unknown"),
        "assigned_shifts": 0,
        "estimated_hours": 0,
        "morning_shifts": 0,
        "evening_shifts": 0,
        "weekend_shifts": 0,
        "requested_available_shifts": requested_by_employee.get(eid, 0),
    } for eid in requested_by_employee}

    for s in shifts:
        for emp in s["assigned_employees"]:
            eid = emp["employee_id"]
            w = workload_by_employee.setdefault(eid, {
                "employee_id": eid,
                "full_name": emp["full_name"],
                "assigned_shifts": 0,
                "estimated_hours": 0,
                "morning_shifts": 0,
                "evening_shifts": 0,
                "weekend_shifts": 0,
                "requested_available_shifts": requested_by_employee.get(eid, 0),
            })
            w["assigned_shifts"] += 1
            w["estimated_hours"] += shift_hours.get(s["shift_type"], 8)
            if s["shift_type"] == "Morning":
                w["morning_shifts"] += 1
            else:
                w["evening_shifts"] += 1
            if s["day_of_week"] in weekend_days:
                w["weekend_shifts"] += 1

    employee_workload_summary = []
    overloaded_employees = []
    under_assigned_employees = []
    zero_assigned_employees = []
    for w in workload_by_employee.values():
        requested = w["requested_available_shifts"]
        w["assigned_pct_of_availability"] = round(w["assigned_shifts"] / requested * 100, 1) if requested else 0.0
        employee_workload_summary.append(w)
        if w["assigned_shifts"] >= constraints["max_shifts_per_week"]:
            overloaded_employees.append(w["employee_id"])
        if requested > 0 and w["assigned_shifts"] == 0:
            zero_assigned_employees.append(w["employee_id"])
        elif requested > 0 and 0 < w["assigned_shifts"] < requested * constraints["fairness_under_assigned_ratio"]:
            under_assigned_employees.append(w["employee_id"])

    employee_workload_summary.sort(key=lambda w: w["employee_id"])

    # Workforce Balance dimension: coefficient of variation of
    # assigned_pct_of_availability (a field already computed above) across
    # employees who submitted availability -- low spread (everyone used
    # about as much of what they offered) scores high; some heavily used
    # while others under-used scores low. No new fairness concept invented.
    pct_values = [w["assigned_pct_of_availability"] for w in employee_workload_summary if w["requested_available_shifts"] > 0]
    if pct_values:
        mean_pct = sum(pct_values) / len(pct_values)
        coefficient_of_variation = (statistics.pstdev(pct_values) / mean_pct) if mean_pct else 0.0
        workforce_balance_score = round(clamp(100 - coefficient_of_variation * 100), 2)
    else:
        workforce_balance_score = 100.0

    dimension_scores = {
        "gross_profit": gross_profit_score,
        "chemistry": chemistry_score_week,
        "reliability": reliability_score_week,
        "workforce_balance": workforce_balance_score,
        "workload_safety": workload_safety_score,
    }
    overall_schedule_score = round(sum(dimension_scores[d] * weights[d] for d in dimension_scores), 2)

    minimum_threshold_check = None
    floors = objective_weights_config["alternatives"][objective].get("minimum_floors")
    if floors:
        violations = {
            dim: {"floor": floor, "actual": dimension_scores[dim]}
            for dim, floor in floors.items() if dimension_scores[dim] < floor
        }
        minimum_threshold_check = {
            "floors": floors, "violations": violations, "meets_minimum_thresholds": not violations,
        }

    explanation = (
        f"{label}: {total_completed}/{total_required} required positions filled "
        f"({coverage_percentage}% coverage) across {branch_city}'s {len(week_dates)}-day week, "
        f"overall schedule score {overall_schedule_score} (gross profit {gross_profit_score}, chemistry {chemistry_score_week}, "
        f"reliability {reliability_score_week}, workforce balance {workforce_balance_score}, workload safety {workload_safety_score}), "
        f"predicted weekly gross profit ₪{predicted_weekly_gross_profit_ils:,.0f}. "
        f"{len(unfilled_shifts)} shift(s) have an unmet staffing gap."
    )

    return {
        "label": label,
        "objective": objective,
        "week_start": week_start_str,
        "week_end": week_end_str,
        "branch_id": branch_id,
        "branch_city": branch_city,
        "shifts": shifts,
        "unfilled_shifts": unfilled_shifts,
        "total_required_assignments": total_required,
        "total_completed_assignments": total_completed,
        "coverage_percentage": coverage_percentage,
        "employee_workload_summary": employee_workload_summary,
        "overall_schedule_score": overall_schedule_score,
        "dimension_scores": dimension_scores,
        "predicted_weekly_sales_ils": predicted_weekly_sales_ils,
        "predicted_weekly_gross_profit_ils": predicted_weekly_gross_profit_ils,
        "minimum_threshold_check": minimum_threshold_check,
        "risk_summary": {
            "average_operational_risk": avg_operational_risk,
            "understaffed_shift_count": understaffed_count,
            "unfilled_shift_count": unfilled_count,
            "overloaded_employee_count": len(overloaded_employees),
            "under_assigned_employee_count": len(under_assigned_employees),
            "zero_assigned_employee_count": len(zero_assigned_employees),
            "overloaded_employee_ids": overloaded_employees,
            "under_assigned_employee_ids": under_assigned_employees,
            "zero_assigned_employee_ids": zero_assigned_employees,
            "compliance_note": (
                "Reflects configured scheduling constraints only "
                "(max_shifts_per_day/week, fairness thresholds) -- no legal labor-law compliance is verified."
            ),
        },
        "explanation": explanation,
    }


def _schedule_fingerprint(schedule):
    return tuple(sorted(
        (s["date"], s["shift_type"], tuple(sorted(e["employee_id"] for e in s["assigned_employees"])))
        for s in schedule["shifts"]
    ))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_schedules(
    data,
    employee_repo=None,
    digital_twin_repo=None,
    submission_repo=None,
    batch_repo=None,
    cycle_repo=None,
    schedule_repo=None,
    sequence_repo=None,
):
    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()
    submission_repo = submission_repo or WeeklyShiftSubmissionRepository()
    batch_repo = batch_repo or ShiftSubmissionBatchRepository()
    cycle_repo = cycle_repo or WeeklySchedulingCycleRepository()
    schedule_repo = schedule_repo or WeeklyScheduleRecommendationRepository()
    sequence_repo = sequence_repo or SequenceRepository()

    request = _validate_generate_request(data)

    batch = batch_repo.get(request["submission_batch_id"])
    if batch is None:
        raise WeeklySchedulingNotFoundError(f"Submission batch {request['submission_batch_id']} not found")
    if batch.get("status") != "confirmed":
        raise WeeklySchedulingConflictError(
            f"Submission batch {request['submission_batch_id']} is not confirmed "
            f"(status={batch.get('status')!r}) -- confirm it before generating schedules"
        )

    submissions = _submissions_for_batch(request["submission_batch_id"], submission_repo)
    submission_dates = sorted({s["date"] for s in submissions})
    if submission_dates:
        week_start = date.fromisoformat(submission_dates[0])
    elif batch.get("week"):
        week_start = date.fromisoformat(batch["week"])
    else:
        # Previously fell back to date.today() here -- a silent, wrong
        # default that would generate a schedule for the WRONG week with
        # no error, if a confirmed batch somehow had zero storable rows
        # (e.g. every row in the file failed validation). Explicit failure
        # is correct: there is no real week to derive from this batch.
        raise WeeklySchedulingConflictError(
            f"Submission batch {request['submission_batch_id']} has no valid submission dates -- "
            "cannot determine which week to generate a schedule for. Re-upload a batch with valid rows."
        )
    week_dates = [week_start + timedelta(days=i) for i in range(7)]

    employees_by_id = {e["employee_id"]: e for e in employee_repo.list_all()}
    twins_by_id = {t["employee_id"]: t for t in digital_twin_repo.list_all()}

    constraints = _load_scheduling_constraints()

    chemistry_lookups = {
        week_date.strftime("%A"): chemistry_percentile_lookup(request["branch_city"], week_date.strftime("%A"))
        for week_date in week_dates
    }
    branch_stats = {
        shift_type: branch_shift_type_stats(request["branch_id"], shift_type)
        for shift_type in VALID_SHIFT_TYPES
    }
    active_twins = [t for t in twins_by_id.values() if employees_by_id.get(t["employee_id"], {}).get("status") == "active"]
    population_avgs = {
        "sales_readiness": (
            sum(t.get("sales_readiness_score", 0) for t in active_twins) / len(active_twins) if active_twins else 0.0
        ),
        "customer_service": (
            sum(t.get("customer_service_score", 0) for t in active_twins) / len(active_twins) if active_twins else 0.0
        ),
    }

    objective_weights_config = _load_objective_weights()

    # Schedule-independent baseline ("fully staffed at required_count,
    # average-quality team, every day this week") so both alternatives'
    # gross_profit dimension scores are computed against the same reference
    # point and stay comparable to each other. Summed per-date (not
    # required_count * 7) since a branch's required headcount can now vary
    # by weekday, or be closed entirely for a given day/shift_type.
    baseline_weekly_gross_profit_ils = sum(
        branch_stats[shift_type]["avg_sales_per_hour"] * branch_stats[shift_type]["avg_hours_per_shift"]
        * (_required_count_for(request["branch_id"], week_date.strftime("%A"), shift_type, request["staffing_override"]) or 0)
        * branch_stats[shift_type]["avg_margin"]
        for week_date in week_dates
        for shift_type in VALID_SHIFT_TYPES
    )

    candidate_schedules = [
        _build_schedule(
            label, objective, week_dates, request["branch_id"], request["branch_city"], request["staffing_override"],
            submissions, employees_by_id, twins_by_id, chemistry_lookups, constraints,
            branch_stats, population_avgs, objective_weights_config, baseline_weekly_gross_profit_ils,
        )
        for label, objective in OBJECTIVES
    ]

    # De-duplicate: a schedule that is byte-for-byte identical to an
    # earlier-listed one (only possible when the eligible pool leaves no
    # real choice for every shift) is dropped rather than kept under a
    # second label -- "must not be identical with different labels".
    seen_fingerprints = set()
    unique_schedules = []
    for schedule in candidate_schedules:
        fingerprint = _schedule_fingerprint(schedule)
        if fingerprint in seen_fingerprints:
            continue
        seen_fingerprints.add(fingerprint)
        unique_schedules.append(schedule)

    sequence_repo.ensure_at_least("scheduling_cycle_id", 0)
    cycle_number = sequence_repo.get_next("scheduling_cycle_id")
    scheduling_cycle_id = f"cycle-{cycle_number:04d}"

    cycle = cycle_repo.create({
        "scheduling_cycle_id": scheduling_cycle_id,
        "submission_batch_id": request["submission_batch_id"],
        "week_start": week_dates[0].isoformat(),
        "week_end": week_dates[-1].isoformat(),
        "branch_id": request["branch_id"],
        "branch_city": request["branch_city"],
        "status": "generated",
        "engine_version": ENGINE_VERSION,
        "schedule_count": len(unique_schedules),
    })

    saved_schedules = []
    sequence_repo.ensure_at_least("schedule_id", 0)
    for schedule in unique_schedules:
        schedule_number = sequence_repo.get_next("schedule_id")
        schedule_id = f"sched-{schedule_number:04d}"
        record = schedule_repo.create({
            "schedule_id": schedule_id,
            "scheduling_cycle_id": scheduling_cycle_id,
            "engine_version": ENGINE_VERSION,
            **schedule,
        })
        saved_schedules.append(record)

    return {"scheduling_cycle": cycle, "schedules": saved_schedules}


def list_cycles(cycle_repo=None):
    cycle_repo = cycle_repo or WeeklySchedulingCycleRepository()
    return cycle_repo.list_all()


def get_cycle_with_schedules(scheduling_cycle_id, cycle_repo=None, schedule_repo=None):
    cycle_repo = cycle_repo or WeeklySchedulingCycleRepository()
    schedule_repo = schedule_repo or WeeklyScheduleRecommendationRepository()

    cycle = cycle_repo.get(scheduling_cycle_id)
    if cycle is None:
        raise WeeklySchedulingNotFoundError(f"Scheduling cycle {scheduling_cycle_id} not found")

    return {"scheduling_cycle": cycle, "schedules": schedule_repo.list_for_cycle(scheduling_cycle_id)}


def get_schedule(schedule_id, schedule_repo=None):
    schedule_repo = schedule_repo or WeeklyScheduleRecommendationRepository()
    schedule = schedule_repo.get(schedule_id)
    if schedule is None:
        raise WeeklySchedulingNotFoundError(f"Schedule {schedule_id} not found")
    return schedule


def select_schedule(schedule_id, selected_by=None, schedule_repo=None, cycle_repo=None):
    schedule_repo = schedule_repo or WeeklyScheduleRecommendationRepository()
    cycle_repo = cycle_repo or WeeklySchedulingCycleRepository()

    existing = schedule_repo.get(schedule_id)
    if existing is None:
        raise WeeklySchedulingNotFoundError(f"Schedule {schedule_id} not found")

    selected = schedule_repo.select(schedule_id, selected_by=selected_by)
    cycle_repo.update(selected["scheduling_cycle_id"], {"status": "schedule_selected"})
    return selected


def export_schedule_csv(schedule_id, schedule_repo=None):
    """Returns (csv_text, filename). Deliberately matches the historical
    shifts.csv schema exactly (shift_id, date, weekday, shift_type,
    branch_id, branch_city, employee_id, employee_name, hours_worked) --
    per the intended product flow, this file is downloaded, optionally
    hand-edited (Excel or a future AI assistant), and re-uploaded as the
    schedule a later Virtual Shift Simulation step evaluates. That
    simulator's contract is "accept any uploaded shifts.csv"; matching the
    existing format is what makes this export usable there without a
    translation step. Only real assignments get a row -- open/unfilled
    positions simply have no row, exactly as a real completed-shifts log
    would (there is no "UNFILLED" placeholder in the historical data this
    format mirrors).

    shift_id here is a schedule-local sequence (1..14), not drawn from the
    same numbering space as historical shifts.csv -- this export is a new,
    not-yet-worked week, so there is no pre-existing shift_id to reuse; it
    only needs to be present and consistent within this file so multiple
    rows for the same shift group together, which a schedule-local counter
    achieves without depending on live sequence state at export time (the
    same schedule must export identically every time it's downloaded).
    """
    schedule = get_schedule(schedule_id, schedule_repo=schedule_repo)
    constraints = _load_scheduling_constraints()
    shift_hours = constraints["shift_hours"]

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([
        "shift_id", "date", "weekday", "shift_type", "branch_id", "branch_city",
        "employee_id", "employee_name", "hours_worked",
    ])

    for shift_number, shift in enumerate(schedule["shifts"], start=1):
        hours_worked = shift_hours.get(shift["shift_type"], 8)
        for emp in shift["assigned_employees"]:
            writer.writerow([
                shift_number, shift["date"], shift["day_of_week"], shift["shift_type"],
                schedule["branch_id"], schedule["branch_city"],
                emp["employee_id"], emp["full_name"], hours_worked,
            ])

    filename = f"{schedule['schedule_id']}_{schedule['week_start']}_{schedule['branch_city'].replace(' ', '_')}_shifts.csv"
    return buffer.getvalue(), filename
