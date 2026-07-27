"""Virtual Shift Simulation (Step 13): evaluates an ALREADY-BUILT weekly
schedule -- deterministically, no LLM/ML -- and predicts its business
outcome. Completely independent from whichever engine produced the
schedule: both entry points (a raw shifts.csv upload, or an existing
WeeklyScheduleRecommendation) converge on the exact same CSV bytes before
anything else happens (see run_simulation: the schedule-export path calls
weekly_scheduling_service.export_schedule_csv() and feeds the result
through the identical parser/validator/simulator as a raw upload), so a
hand-edited file and a Planning-Engine-generated one are evaluated
identically.

Key difference from the Planning Engine (Step 12): the Planning Engine
snapshots Digital Twin scores at GENERATION time so historical schedules
never change. The simulator instead always reads CURRENT Digital Twin
scores at SIMULATION time -- it's answering "what would this schedule do
with today's workforce," which is the whole point of later comparing a
prediction against actual results. A twin_snapshot is still stored on the
simulation record for audit/reproducibility of that one run.

Two kinds of "stop and ask" flow, both non-AI and both resolved through
their own approve/cancel endpoint before metrics are computed:

- Unknown employees (status "needs_correction"): an employee_id that
  doesn't exist BLOCKS THE WHOLE SIMULATION, not just that row -- a bad
  identity would make headcount/coverage silently wrong. A deterministic
  difflib name-similarity check (no AI/LLM) suggests the likely intended
  employee when the given name is close to a real one (e.g. "Avivv" ->
  "Aviv"); the manager accepts suggestions (partially or all at once) via
  apply_corrections, or ignores them and re-uploads a manually fixed file.
- Availability conflicts (status "pending_confirmation"): if any assignment
  doesn't match a CONFIRMED WeeklyShiftSubmissions record for its exact
  date/shift, every conflict is listed and explained -- this is a business
  warning, not an identity problem, so it's resolved via resolve_simulation
  (approve some/all conflicts, or cancel). Both flows record every
  approval/correction for audit. See conftest.py-style dependency injection
  throughout for testability.
"""
import csv
import difflib
import io
import os
from datetime import date, datetime, timedelta, timezone

from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.employee_repository import EmployeeRepository
from repositories.shift_simulation_repository import ShiftSimulationRepository
from repositories.shift_submission_batch_repository import ShiftSubmissionBatchRepository
from repositories.sequence_repository import SequenceRepository
from repositories.weekly_schedule_recommendation_repository import WeeklyScheduleRecommendationRepository
from repositories.weekly_scheduling_cycle_repository import WeeklySchedulingCycleRepository
from repositories.weekly_shift_submission_repository import WeeklyShiftSubmissionRepository
from services import branch_service
from services import weekly_scheduling_service
from services.virtual_shift_service import (
    COMBINATION_WEIGHTS,
    VALID_SHIFT_TYPES,
    _branch_shift_type_stats as branch_shift_type_stats,
    _chemistry_percentile_lookup as chemistry_percentile_lookup,
    _combo_chemistry as combo_chemistry,
    _compute_burnout as compute_burnout,
)

REQUIRED_COLUMNS = {
    "shift_id", "date", "weekday", "shift_type", "branch_id", "branch_city",
    "employee_id", "employee_name", "hours_worked",
}
MAX_HOURS_WORKED = 16.0
MAX_LISTED_ITEMS = 50

LOW_RELIABILITY_THRESHOLD = 50.0
NAME_SUGGESTION_CUTOFF = 0.6  # difflib.get_close_matches similarity ratio (0-1); 0.6 is difflib's own default

# How many days in the past a simulated schedule's shift dates may still be
# accepted. Same rationale and default as shift_submission_service.py's
# SHIFT_REQUEST_MAX_PAST_DAYS (historical operational data is still being
# imported during development) -- kept as its own setting rather than a
# shared one, since the two domains (submitted availability vs. an
# already-built schedule being simulated) may need different limits later.
# Future dates are always accepted, unaffected by this setting.
SIMULATION_MAX_PAST_DAYS = int(os.getenv("SIMULATION_MAX_PAST_DAYS", "30"))

TWIN_SNAPSHOT_FIELDS = [
    "sales_readiness_score", "customer_service_score", "reliability_score",
    "teamwork_score", "availability_score", "profile_confidence",
    "overall_twin_score", "twin_version",
]

# Overall Simulation Score weights -- documented, sum to 1.0. Team quality
# and coverage matter most (can this schedule actually run and perform);
# burnout/operational risk are penalties for how sustainably/safely it runs.
SCORE_WEIGHTS = {
    "team_performance": 0.35,
    "staffing_coverage": 0.25,
    "burnout": 0.20,
    "operational_risk": 0.20,
}


class SimulationValidationError(Exception):
    def __init__(self, errors):
        self.errors = errors if isinstance(errors, list) else [errors]
        super().__init__("; ".join(str(e) for e in self.errors))


class SimulationNotFoundError(Exception):
    pass


class SimulationConflictError(Exception):
    pass


# ---------------------------------------------------------------------------
# Parsing + validation
# ---------------------------------------------------------------------------

def _parse_csv_rows(file_bytes):
    text = file_bytes.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise SimulationValidationError("CSV file is empty or has no header row")

    missing_columns = REQUIRED_COLUMNS - set(reader.fieldnames)
    if missing_columns:
        raise SimulationValidationError(f"Missing required columns: {sorted(missing_columns)}")

    return list(reader)


def _suggest_employee(given_name, employees_by_id):
    """Deterministic fuzzy-match suggestion for an unresolvable employee
    name, using Python's stdlib difflib (SequenceMatcher-based similarity
    ratio) -- no AI/LLM involved. Returns {suggested_employee_id,
    suggested_full_name} or None if nothing is close enough.
    """
    if not given_name:
        return None
    names_by_lower = {e["full_name"].lower(): e for e in employees_by_id.values()}
    matches = difflib.get_close_matches(given_name.lower(), names_by_lower.keys(), n=1, cutoff=NAME_SUGGESTION_CUTOFF)
    if not matches:
        return None
    matched_employee = names_by_lower[matches[0]]
    return {
        "suggested_employee_id": matched_employee["employee_id"],
        "suggested_full_name": matched_employee["full_name"],
    }


def _validate_rows(raw_rows, employees_by_id):
    """Row-level validation. Returns (valid_records, row_errors, warnings,
    unknown_employee_errors).

    Hard errors (invalid branch/shift_type/date, duplicates) exclude just
    that row from simulation. Warnings (inactive employee, weekday/date
    mismatch) never exclude a row -- see resolve_simulation for how
    business warnings like availability conflicts stay non-blocking.

    Unknown employees (an employee_id that doesn't exist) are different:
    they are collected separately in unknown_employee_errors and BLOCK THE
    ENTIRE SIMULATION (see run_simulation) rather than just being excluded
    row-by-row -- an unresolvable identity makes headcount/coverage
    silently wrong, so the whole run stops until every one is either
    corrected (see apply_corrections) or the file is fixed and re-uploaded.
    """
    row_errors = []
    warnings = []
    unknown_employee_errors = []
    valid_records = []
    seen_in_file = set()
    today = date.today()
    earliest_allowed_date = today - timedelta(days=SIMULATION_MAX_PAST_DAYS)
    branch_cities = branch_service.get_branch_city_map()

    for index, row in enumerate(raw_rows, start=2):  # row 1 is the header
        errors = []

        try:
            shift_id = row.get("shift_id")
            int(shift_id)
        except (TypeError, ValueError):
            errors.append("shift_id must be an integer")

        employee_id_raw = row.get("employee_id")
        employee_id = None
        employee = None
        try:
            employee_id = int(employee_id_raw)
            employee = employees_by_id.get(employee_id)
        except (TypeError, ValueError):
            employee_id = None

        if employee is None:
            given_name = (row.get("employee_name") or "").strip()
            suggestion = _suggest_employee(given_name, employees_by_id)
            if suggestion:
                message = f'Employee "{given_name}" was not found. Did you mean "{suggestion["suggested_full_name"]}"?'
            elif employee_id_raw not in (None, ""):
                message = f"employee_id {employee_id_raw!r} does not exist in the system"
            else:
                message = "employee_id/employee_name could not be resolved to a known employee"
            unknown_employee_errors.append({
                "row": index,
                "given_employee_id": employee_id_raw,
                "given_employee_name": given_name or None,
                "message": message,
                **(suggestion or {}),
            })
            continue  # can't validate/simulate an unresolvable employee any further
        elif employee.get("status") != "active":
            warnings.append({
                "row": index,
                "message": f"employee_id {employee_id} ({employee['full_name']}) is inactive",
            })

        branch_id = None
        try:
            branch_id = int(row["branch_id"])
            if branch_id not in branch_cities:
                errors.append(f"branch_id {branch_id} does not exist")
        except (TypeError, ValueError, KeyError):
            errors.append("branch_id must be an integer")

        raw_date = (row.get("date") or "").strip()
        parsed_date = None
        try:
            parsed_date = date.fromisoformat(raw_date)
            if parsed_date < earliest_allowed_date:
                errors.append(
                    f"date {raw_date} is more than {SIMULATION_MAX_PAST_DAYS} days in the past -- "
                    "a schedule can only be simulated for a recent or future date"
                )
        except ValueError:
            errors.append(f"date {raw_date!r} is not a valid ISO date (YYYY-MM-DD)")

        actual_weekday = parsed_date.strftime("%A") if parsed_date else None
        file_weekday = (row.get("weekday") or "").strip()
        if actual_weekday and file_weekday and file_weekday.lower() != actual_weekday.lower():
            warnings.append({
                "row": index,
                "message": f"weekday {file_weekday!r} does not match the actual weekday for {raw_date} ({actual_weekday}) -- ignored, {actual_weekday} used",
            })

        shift_type = (row.get("shift_type") or "").strip()
        normalized_shift_type = next(
            (s for s in VALID_SHIFT_TYPES if s.lower() == shift_type.lower()), None
        )
        if normalized_shift_type is None:
            errors.append(f"shift_type must be one of {VALID_SHIFT_TYPES}")

        hours_worked = None
        try:
            hours_worked = float(row["hours_worked"])
            if not (0 < hours_worked <= MAX_HOURS_WORKED):
                errors.append(f"hours_worked must be greater than 0 and at most {MAX_HOURS_WORKED}")
        except (TypeError, ValueError, KeyError):
            errors.append("hours_worked must be numeric")

        if errors:
            row_errors.append({"row": index, "errors": errors})
            continue

        key = (employee_id, int(row["shift_id"]))
        if key in seen_in_file:
            row_errors.append({"row": index, "errors": [f"duplicate employee_id {employee_id} + shift_id {row['shift_id']}"]})
            continue
        seen_in_file.add(key)

        valid_records.append({
            "employee_id": employee_id,
            "employee_name": employee["full_name"] if employee else (row.get("employee_name") or "Unknown"),
            "branch_id": branch_id,
            "date": raw_date,
            "weekday": actual_weekday,
            "shift_type": normalized_shift_type,
            "hours_worked": hours_worked,
            "_row": index,
        })

    # Overlap check: same employee assigned twice on the same date (two
    # different shift slots) is a physical impossibility, checked across the
    # whole valid set since it spans multiple rows.
    by_employee_date = {}
    for record in valid_records:
        by_employee_date.setdefault((record["employee_id"], record["date"]), []).append(record)

    overlapping_rows = set()
    for (employee_id, day), records in by_employee_date.items():
        if len(records) > 1:
            for record in records:
                overlapping_rows.add(record["_row"])
            row_errors.append({
                "row": records[0]["_row"],
                "errors": [f"employee_id {employee_id} is assigned to {len(records)} overlapping shifts on {day}"],
            })

    valid_records = [r for r in valid_records if r["_row"] not in overlapping_rows]
    for record in valid_records:
        del record["_row"]

    row_errors.sort(key=lambda e: e["row"])
    return valid_records, row_errors, warnings, unknown_employee_errors


def _group_into_shifts(valid_records):
    groups = {}
    for record in valid_records:
        key = (record["branch_id"], record["date"], record["shift_type"])
        groups.setdefault(key, {
            "branch_id": record["branch_id"],
            "date": record["date"],
            "day_of_week": record["weekday"],
            "shift_type": record["shift_type"],
            "assignments": [],
        })["assignments"].append({
            "employee_id": record["employee_id"],
            "employee_name": record["employee_name"],
            "hours_worked": record["hours_worked"],
        })
    return [groups[key] for key in sorted(groups.keys())]


# ---------------------------------------------------------------------------
# Availability conflict detection
# ---------------------------------------------------------------------------

def _check_availability_conflicts(shifts, submission_repo, batch_repo):
    """Cross-checks each assignment against CONFIRMED WeeklyShiftSubmissions.
    Only checks dates for which at least one confirmed submission exists
    anywhere -- "when a matching batch exists" -- so a schedule for a week
    nobody submitted availability for produces zero conflicts, not a wall of
    false positives.
    """
    confirmed_batch_ids = {b["batch_id"] for b in batch_repo.list_all() if b.get("status") == "confirmed"}
    if not confirmed_batch_ids:
        return []

    all_submissions = [s for s in submission_repo.list_all() if s.get("batch_id") in confirmed_batch_ids]
    submission_index = {}
    dates_with_data = set()
    for s in all_submissions:
        submission_index[(s["employee_id"], s["date"], s["shift_type"])] = s.get("available")
        dates_with_data.add(s["date"])

    conflicts = []
    counter = 0
    for shift in shifts:
        if shift["date"] not in dates_with_data:
            continue
        for assignment in shift["assignments"]:
            available = submission_index.get((assignment["employee_id"], shift["date"], shift["shift_type"]))
            if available is True:
                continue
            counter += 1
            reason = (
                "submitted as unavailable for this exact date/shift" if available is False
                else "did not submit availability for this exact date/shift"
            )
            conflicts.append({
                "conflict_id": f"conflict-{counter}",
                "employee_id": assignment["employee_id"],
                "employee_name": assignment["employee_name"],
                "date": shift["date"],
                "shift_type": shift["shift_type"],
                "reason": reason,
            })
    return conflicts


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def _avg(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else 0.0


def _compute_shift_metrics(shift, twins_by_id, chemistry_lookup):
    # Weekday-aware -- a branch can require a different headcount per day,
    # or have no shift at all for a given day/shift_type (e.g. closed).
    # An uploaded/hand-edited schedule can still include a shift on a day
    # the branch is closed; that's treated as requiring 0 (nothing to
    # cover), not fabricated as understaffed.
    required = weekly_scheduling_service._required_count_for(
        shift["branch_id"], shift["day_of_week"], shift["shift_type"],
    ) or 0

    members = []
    for a in shift["assignments"]:
        twin = twins_by_id.get(a["employee_id"])
        if twin is not None:
            members.append({"employee_id": a["employee_id"], "full_name": a["employee_name"], "twin": twin})

    avg_sales = round(_avg([m["twin"].get("sales_readiness_score") for m in members]), 2)
    avg_service = round(_avg([m["twin"].get("customer_service_score") for m in members]), 2)
    avg_reliability = round(_avg([m["twin"].get("reliability_score") for m in members]), 2)
    avg_teamwork = round(_avg([m["twin"].get("teamwork_score") for m in members]), 2)
    avg_availability = round(_avg([m["twin"].get("availability_score") for m in members]), 2)
    chemistry_score = round(combo_chemistry(members, chemistry_lookup), 2) if len(members) >= 2 else None

    team_score = round(
        avg_sales * COMBINATION_WEIGHTS["sales_readiness"]
        + avg_service * COMBINATION_WEIGHTS["customer_service"]
        + avg_reliability * COMBINATION_WEIGHTS["reliability"]
        + avg_teamwork * COMBINATION_WEIGHTS["teamwork"]
        + avg_availability * COMBINATION_WEIGHTS["availability_fit"]
        + (chemistry_score if chemistry_score is not None else 50.0) * COMBINATION_WEIGHTS["chemistry"],
        2,
    ) if members else 0.0

    assigned_count = len(shift["assignments"])
    staffing_status = "full" if assigned_count >= required else ("unfilled" if assigned_count == 0 else "understaffed")

    return {
        "required_employee_count": required,
        "assigned_count": assigned_count,
        "members_with_twin_count": len(members),
        "team_score": team_score,
        "chemistry_score": chemistry_score,
        "reliability_score": avg_reliability,
        "sales_readiness_score": avg_sales,
        "staffing_status": staffing_status,
    }


def _explanations(coverage, team_performance, chemistry, burnout, overall):
    return {
        "predicted_weekly_sales_ils": (
            "Sum over every shift of this branch/shift-type's historical average sales-per-hour "
            "(shifts.csv/sales.csv) x the actual hours_worked in the uploaded schedule x headcount, "
            "scaled by the assigned team's average sales-readiness relative to the company-wide average."
        ),
        "team_performance_score": (
            f"Coverage-weighted average of each shift's team score ({team_performance}), using the same "
            "weighted formula as the Planning Engine (sales readiness, service, reliability, teamwork, "
            "availability, chemistry) against each employee's CURRENT Digital Twin."
        ),
        "team_chemistry_score": (
            f"Average historical chemistry percentile ({chemistry}) across shifts with 2+ Digital-Twin-having "
            "employees, from real shared-shift sales/profit/cash-issue history (shifts.csv/sales.csv). "
            "Shifts with fewer than 2 such employees are excluded, not scored as neutral."
        ),
        "staffing_coverage_percentage": (
            f"Total assigned headcount / total required headcount ({coverage}%), where 'required' comes from "
            "the same staffing_requirements.json config the Planning Engine uses -- the uploaded file itself "
            "declares no required count."
        ),
        "burnout_risk_score": (
            f"Per employee: 60% weight on assigned-shifts-this-week vs the configured weekly cap, 40% weight "
            "on their longest consecutive-working-day streak vs the configured threshold ({burnout} = average "
            "across everyone assigned). Computed from the uploaded file's own assignments, since a hand-edited "
            "schedule may not respect the Planning Engine's constraints at all."
        ),
        "overall_simulation_score": (
            f"Weighted blend ({overall}): {int(SCORE_WEIGHTS['team_performance']*100)}% team performance, "
            f"{int(SCORE_WEIGHTS['staffing_coverage']*100)}% staffing coverage, "
            f"{int(SCORE_WEIGHTS['burnout']*100)}% inverse burnout risk, "
            f"{int(SCORE_WEIGHTS['operational_risk']*100)}% inverse operational risk (100 - average reliability)."
        ),
    }


def _finalize_simulation(shifts, employee_repo, digital_twin_repo):
    employees_by_id = {e["employee_id"]: e for e in employee_repo.list_all()}
    twins_by_id = {t["employee_id"]: t for t in digital_twin_repo.list_all()}

    involved_ids = {a["employee_id"] for s in shifts for a in s["assignments"]}
    twin_snapshot = {
        str(eid): {field: twins_by_id[eid].get(field) for field in TWIN_SNAPSHOT_FIELDS}
        for eid in involved_ids if eid in twins_by_id
    }

    constraints = weekly_scheduling_service._load_scheduling_constraints()
    branch_cities = branch_service.get_branch_city_map()

    chemistry_cache = {}
    branch_stats_cache = {}
    for shift in shifts:
        branch_city = branch_cities.get(shift["branch_id"], "")
        chem_key = (branch_city, shift["day_of_week"])
        if chem_key not in chemistry_cache:
            chemistry_cache[chem_key] = chemistry_percentile_lookup(branch_city, shift["day_of_week"]) if branch_city else {}
        stats_key = (shift["branch_id"], shift["shift_type"])
        if stats_key not in branch_stats_cache:
            branch_stats_cache[stats_key] = branch_shift_type_stats(shift["branch_id"], shift["shift_type"])

    active_twins = [t for t in twins_by_id.values() if employees_by_id.get(t["employee_id"], {}).get("status") == "active"]
    population_avg_sales_readiness = (
        sum(t.get("sales_readiness_score", 0) for t in active_twins) / len(active_twins) if active_twins else 0.0
    )

    shift_results = []
    predicted_weekly_sales_ils = 0.0
    for shift in shifts:
        chem_key = (branch_cities.get(shift["branch_id"], ""), shift["day_of_week"])
        metrics = _compute_shift_metrics(shift, twins_by_id, chemistry_cache[chem_key])

        stats = branch_stats_cache[(shift["branch_id"], shift["shift_type"])]
        avg_hours = _avg([a["hours_worked"] for a in shift["assignments"]])
        multiplier = (metrics["sales_readiness_score"] / population_avg_sales_readiness) if population_avg_sales_readiness else 1.0
        predicted_weekly_sales_ils += stats["avg_sales_per_hour"] * avg_hours * metrics["assigned_count"] * multiplier

        shift_results.append({
            "branch_id": shift["branch_id"],
            "branch_city": branch_cities.get(shift["branch_id"], ""),
            "date": shift["date"],
            "day_of_week": shift["day_of_week"],
            "shift_type": shift["shift_type"],
            "assigned_employees": [{"employee_id": a["employee_id"], "full_name": a["employee_name"], "hours_worked": a["hours_worked"]} for a in shift["assignments"]],
            **metrics,
        })
    predicted_weekly_sales_ils = round(predicted_weekly_sales_ils, 2)

    total_required = sum(s["required_employee_count"] for s in shift_results)
    total_assigned = sum(s["assigned_count"] for s in shift_results)
    staffing_coverage_percentage = round(total_assigned / total_required * 100, 1) if total_required else 0.0

    quality_weighted_sum = sum(s["team_score"] * s["assigned_count"] for s in shift_results)
    team_performance_score = round(quality_weighted_sum / total_assigned, 2) if total_assigned else 0.0

    chemistry_values = [s["chemistry_score"] for s in shift_results if s["chemistry_score"] is not None]
    team_chemistry_score = round(_avg(chemistry_values), 2) if chemistry_values else None

    burnout_by_employee = compute_burnout(shifts, constraints)
    avg_burnout = round(_avg([b["burnout_score"] for b in burnout_by_employee.values()]), 2) if burnout_by_employee else 0.0

    avg_operational_risk = round(
        _avg([100 - s["reliability_score"] for s in shift_results if s["members_with_twin_count"] > 0]), 2
    )

    overall_simulation_score = round(
        team_performance_score * SCORE_WEIGHTS["team_performance"]
        + staffing_coverage_percentage * SCORE_WEIGHTS["staffing_coverage"]
        + (100 - avg_burnout) * SCORE_WEIGHTS["burnout"]
        + (100 - avg_operational_risk) * SCORE_WEIGHTS["operational_risk"],
        2,
    )

    high_risk_shifts = []
    for s in shift_results:
        shift_burnout_flags = [
            burnout_by_employee[a["employee_id"]]["high_risk"]
            for a in s["assigned_employees"] if a["employee_id"] in burnout_by_employee
        ]
        is_high_risk = (
            s["staffing_status"] != "full"
            or (s["members_with_twin_count"] > 0 and s["reliability_score"] < LOW_RELIABILITY_THRESHOLD)
            or any(shift_burnout_flags)
        )
        if is_high_risk:
            high_risk_shifts.append({
                "date": s["date"], "day_of_week": s["day_of_week"], "shift_type": s["shift_type"],
                "branch_city": s["branch_city"], "staffing_status": s["staffing_status"],
                "reliability_score": s["reliability_score"],
                "has_burnout_risk_employee": any(shift_burnout_flags),
            })

    weekend_days = set(constraints["weekend_days"])
    employee_workload_distribution = []
    workload_by_employee = {}
    for shift in shifts:
        for a in shift["assignments"]:
            w = workload_by_employee.setdefault(a["employee_id"], {
                "employee_id": a["employee_id"], "full_name": a["employee_name"],
                "assigned_shifts": 0, "total_hours_worked": 0.0,
                "morning_shifts": 0, "evening_shifts": 0, "weekend_shifts": 0,
            })
            w["assigned_shifts"] += 1
            w["total_hours_worked"] += a["hours_worked"]
            if shift["shift_type"] == "Morning":
                w["morning_shifts"] += 1
            else:
                w["evening_shifts"] += 1
            if shift["day_of_week"] in weekend_days:
                w["weekend_shifts"] += 1

    for employee_id, w in workload_by_employee.items():
        w["total_hours_worked"] = round(w["total_hours_worked"], 2)
        burnout = burnout_by_employee.get(employee_id, {})
        w["burnout_score"] = burnout.get("burnout_score", 0.0)
        w["burnout_high_risk"] = burnout.get("high_risk", False)
        w["longest_consecutive_days"] = burnout.get("longest_consecutive_days", 0)
        employee_workload_distribution.append(w)
    employee_workload_distribution.sort(key=lambda w: w["employee_id"])

    return {
        "shifts": shift_results,
        "predicted_weekly_sales_ils": predicted_weekly_sales_ils,
        "team_performance_score": team_performance_score,
        "team_chemistry_score": team_chemistry_score,
        "staffing_coverage_percentage": staffing_coverage_percentage,
        "burnout_risk_score": avg_burnout,
        "overall_simulation_score": overall_simulation_score,
        "high_risk_shifts": high_risk_shifts,
        "employee_workload_distribution": employee_workload_distribution,
        "twin_snapshot": twin_snapshot,
        "explanations": _explanations(
            staffing_coverage_percentage, team_performance_score, team_chemistry_score,
            avg_burnout, overall_simulation_score,
        ),
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_simulation(
    file_bytes=None,
    schedule_id=None,
    filename=None,
    uploaded_by=None,
    employee_repo=None,
    digital_twin_repo=None,
    submission_repo=None,
    batch_repo=None,
    schedule_repo=None,
    cycle_repo=None,
    simulation_repo=None,
    sequence_repo=None,
):
    if bool(file_bytes) == bool(schedule_id):
        raise SimulationValidationError("Provide exactly one of: file_bytes, schedule_id")

    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()
    submission_repo = submission_repo or WeeklyShiftSubmissionRepository()
    batch_repo = batch_repo or ShiftSubmissionBatchRepository()
    schedule_repo = schedule_repo or WeeklyScheduleRecommendationRepository()
    cycle_repo = cycle_repo or WeeklySchedulingCycleRepository()
    simulation_repo = simulation_repo or ShiftSimulationRepository()
    sequence_repo = sequence_repo or SequenceRepository()

    # Traceability lineage (Shift Requests file -> import batch -> schedule
    # cycle -> selected schedule -> simulation): previously only
    # source_schedule_id was stored, requiring a 2-hop lookup (schedule ->
    # cycle -> batch) to answer "which Shift Requests file produced this
    # simulation". Denormalized onto the simulation record directly so a
    # single record answers that question.
    source_scheduling_cycle_id = None
    source_submission_batch_id = None

    if schedule_id is not None:
        try:
            source_schedule = weekly_scheduling_service.get_schedule(schedule_id, schedule_repo=schedule_repo)
            csv_text, exported_filename = weekly_scheduling_service.export_schedule_csv(schedule_id, schedule_repo=schedule_repo)
        except weekly_scheduling_service.WeeklySchedulingNotFoundError as exc:
            raise SimulationNotFoundError(str(exc)) from exc
        file_bytes = csv_text.encode("utf-8")
        filename = exported_filename
        source = "schedule_export"
        source_schedule_id = schedule_id
        source_scheduling_cycle_id = source_schedule.get("scheduling_cycle_id")
        if source_scheduling_cycle_id:
            source_cycle = cycle_repo.get(source_scheduling_cycle_id)
            source_submission_batch_id = source_cycle.get("submission_batch_id") if source_cycle else None
    else:
        source = "csv_upload"
        source_schedule_id = None

    raw_rows = _parse_csv_rows(file_bytes)
    employees_by_id = {e["employee_id"]: e for e in employee_repo.list_all()}
    valid_records, row_errors, warnings, unknown_employee_errors = _validate_rows(raw_rows, employees_by_id)

    sequence_repo.ensure_at_least("simulation_id", 0)
    simulation_number = sequence_repo.get_next("simulation_id")
    simulation_id = f"sim-{simulation_number:04d}"

    # Unknown employees block the ENTIRE simulation (not just their own row)
    # -- an unresolvable identity would make headcount/coverage silently
    # wrong. The manager must either accept a suggested correction (see
    # apply_corrections) or fix the file and re-upload; other row-level
    # errors (bad branch/date/shift_type/duplicates) still just exclude
    # that one row, unchanged from before.
    if unknown_employee_errors:
        return simulation_repo.create({
            "simulation_id": simulation_id,
            "source": source,
            "source_schedule_id": source_schedule_id,
            "source_scheduling_cycle_id": source_scheduling_cycle_id,
            "source_submission_batch_id": source_submission_batch_id,
            "filename": filename or "shifts.csv",
            "uploaded_by": uploaded_by or "Manager",
            "status": "needs_correction",
            "row_count": len(raw_rows),
            "rows_valid": len(valid_records),
            "rows_invalid": len(row_errors) + len(unknown_employee_errors),
            "row_errors": row_errors[:MAX_LISTED_ITEMS],
            "warnings": warnings[:MAX_LISTED_ITEMS],
            "unknown_employee_errors": unknown_employee_errors,
            "applied_corrections": {},
            "raw_rows": raw_rows,
        })

    if not valid_records:
        raise SimulationValidationError(
            [e["errors"] for e in row_errors] if row_errors else ["No valid rows to simulate"]
        )

    shifts = _group_into_shifts(valid_records)
    branch_ids = sorted({s["branch_id"] for s in shifts})
    dates_involved = sorted({s["date"] for s in shifts})

    conflicts = _check_availability_conflicts(shifts, submission_repo, batch_repo)

    base_record = {
        "simulation_id": simulation_id,
        "source": source,
        "source_schedule_id": source_schedule_id,
        "source_scheduling_cycle_id": source_scheduling_cycle_id,
        "source_submission_batch_id": source_submission_batch_id,
        "filename": filename or "shifts.csv",
        "uploaded_by": uploaded_by or "Manager",
        "week_start": dates_involved[0],
        "week_end": dates_involved[-1],
        "branch_ids": branch_ids,
        "row_count": len(raw_rows),
        "rows_valid": len(valid_records),
        "rows_invalid": len(row_errors),
        "row_errors": row_errors[:MAX_LISTED_ITEMS],
        "warnings": warnings[:MAX_LISTED_ITEMS],
        "parsed_shifts": shifts,
        "approved_conflict_ids": [],
    }

    if conflicts:
        return simulation_repo.create({
            **base_record,
            "status": "pending_confirmation",
            "availability_conflicts": conflicts,
        })

    outputs = _finalize_simulation(shifts, employee_repo, digital_twin_repo)
    now = datetime.now(timezone.utc).isoformat()
    return simulation_repo.create({
        **base_record,
        "status": "completed",
        "availability_conflicts": [],
        "resolved_at": now,
        **outputs,
    })


def apply_corrections(
    simulation_id,
    corrections=None,
    accept_all_suggestions=False,
    cancel=False,
    simulation_repo=None,
    employee_repo=None,
    digital_twin_repo=None,
    submission_repo=None,
    batch_repo=None,
):
    """Resolve a "needs_correction" simulation (see run_simulation): apply
    one or more row -> corrected employee_id mappings. corrections may be
    partial across multiple calls, same accumulation pattern as
    resolve_simulation for availability conflicts -- the simulation only
    re-validates and proceeds once every unknown-employee row has been
    corrected. accept_all_suggestions=True is a shortcut that accepts every
    row that has a suggested_employee_id in one call. The manager's other
    option -- ignore the suggestion and fix the CSV by hand -- doesn't go
    through this function at all; they just call run_simulation again with
    a corrected file.
    """
    simulation_repo = simulation_repo or ShiftSimulationRepository()
    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()
    submission_repo = submission_repo or WeeklyShiftSubmissionRepository()
    batch_repo = batch_repo or ShiftSubmissionBatchRepository()

    record = simulation_repo.get(simulation_id)
    if record is None:
        raise SimulationNotFoundError(f"Simulation {simulation_id} not found")
    if record["status"] != "needs_correction":
        raise SimulationConflictError(
            f"Simulation {simulation_id} is not awaiting corrections (status={record['status']!r})"
        )

    now = datetime.now(timezone.utc).isoformat()

    if cancel:
        return simulation_repo.update(simulation_id, {"status": "cancelled", "resolved_at": now})

    employees_by_id = {e["employee_id"]: e for e in employee_repo.list_all()}
    pending_issues = {str(issue["row"]): issue for issue in record["unknown_employee_errors"]}

    applied = dict(record.get("applied_corrections", {}))

    if accept_all_suggestions:
        for row_str, issue in pending_issues.items():
            if "suggested_employee_id" in issue and row_str not in applied:
                applied[row_str] = issue["suggested_employee_id"]

    if corrections:
        for row_key, employee_id in corrections.items():
            row_str = str(row_key)
            if row_str not in pending_issues:
                raise SimulationValidationError([f"Unknown correction target row {row_str}"])
            try:
                employee_id = int(employee_id)
            except (TypeError, ValueError):
                raise SimulationValidationError([f"corrections[{row_str}] must be an integer employee_id"])
            if employee_id not in employees_by_id:
                raise SimulationValidationError([f"corrections[{row_str}]: employee_id {employee_id} does not exist"])
            applied[row_str] = employee_id

    remaining_unknown_rows = [row_str for row_str in pending_issues if row_str not in applied]
    if remaining_unknown_rows:
        return simulation_repo.update(simulation_id, {"applied_corrections": applied})

    # Every unknown-employee row now has a correction -- rebuild the raw
    # rows with corrections applied and re-run the exact same validation +
    # simulation pipeline a normal upload would go through.
    corrected_rows = []
    for index, row in enumerate(record["raw_rows"], start=2):
        row = dict(row)
        if str(index) in applied:
            corrected_employee = employees_by_id[applied[str(index)]]
            row["employee_id"] = str(corrected_employee["employee_id"])
            row["employee_name"] = corrected_employee["full_name"]
        corrected_rows.append(row)

    valid_records, row_errors, warnings, unknown_employee_errors = _validate_rows(corrected_rows, employees_by_id)
    if unknown_employee_errors:
        # Shouldn't happen -- every originally-unknown row was corrected to
        # a real employee_id above -- but never silently drop a genuine
        # validation failure if it somehow does.
        raise SimulationValidationError([e["message"] for e in unknown_employee_errors])
    if not valid_records:
        raise SimulationValidationError(row_errors or ["No valid rows to simulate after applying corrections"])

    shifts = _group_into_shifts(valid_records)
    branch_ids = sorted({s["branch_id"] for s in shifts})
    dates_involved = sorted({s["date"] for s in shifts})
    conflicts = _check_availability_conflicts(shifts, submission_repo, batch_repo)

    base_updates = {
        "applied_corrections": applied,
        "week_start": dates_involved[0],
        "week_end": dates_involved[-1],
        "branch_ids": branch_ids,
        "rows_valid": len(valid_records),
        "rows_invalid": len(row_errors),
        "row_errors": row_errors[:MAX_LISTED_ITEMS],
        "warnings": warnings[:MAX_LISTED_ITEMS],
        "parsed_shifts": shifts,
        "approved_conflict_ids": [],
    }

    if conflicts:
        return simulation_repo.update(simulation_id, {
            **base_updates,
            "status": "pending_confirmation",
            "availability_conflicts": conflicts,
        })

    outputs = _finalize_simulation(shifts, employee_repo, digital_twin_repo)
    return simulation_repo.update(simulation_id, {
        **base_updates,
        "status": "completed",
        "availability_conflicts": [],
        "resolved_at": now,
        **outputs,
    })


def resolve_simulation(
    simulation_id,
    approve_conflict_ids=None,
    cancel=False,
    simulation_repo=None,
    employee_repo=None,
    digital_twin_repo=None,
):
    simulation_repo = simulation_repo or ShiftSimulationRepository()
    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()

    record = simulation_repo.get(simulation_id)
    if record is None:
        raise SimulationNotFoundError(f"Simulation {simulation_id} not found")
    if record["status"] != "pending_confirmation":
        raise SimulationConflictError(
            f"Simulation {simulation_id} is not pending confirmation (status={record['status']!r})"
        )

    now = datetime.now(timezone.utc).isoformat()

    if cancel:
        return simulation_repo.update(simulation_id, {"status": "cancelled", "resolved_at": now})

    all_conflict_ids = {c["conflict_id"] for c in record["availability_conflicts"]}
    requested = set(approve_conflict_ids or [])
    unknown = requested - all_conflict_ids
    if unknown:
        raise SimulationValidationError([f"Unknown conflict_id(s): {sorted(unknown)}"])

    already_approved = set(record.get("approved_conflict_ids", []))
    newly_approved = already_approved | requested

    if newly_approved < all_conflict_ids:
        return simulation_repo.update(simulation_id, {"approved_conflict_ids": sorted(newly_approved)})

    outputs = _finalize_simulation(record["parsed_shifts"], employee_repo, digital_twin_repo)
    return simulation_repo.update(simulation_id, {
        "approved_conflict_ids": sorted(newly_approved),
        "status": "completed",
        "resolved_at": now,
        **outputs,
    })


def get_simulation(simulation_id, simulation_repo=None):
    simulation_repo = simulation_repo or ShiftSimulationRepository()
    record = simulation_repo.get(simulation_id)
    if record is None:
        raise SimulationNotFoundError(f"Simulation {simulation_id} not found")
    return record


def list_simulations(simulation_repo=None):
    simulation_repo = simulation_repo or ShiftSimulationRepository()
    return simulation_repo.list_all()
