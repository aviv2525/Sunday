"""Duplicate-employee cleanup migration. Approved plan (see audit report):

Keep one employee per duplicate normalized full_name, hard-delete the rest,
and remove every trace of the deleted employee_ids from every table/file
that could reference them. Deterministic and idempotent -- safe to re-run;
already-deleted rows/files are simply skipped.

DELETE_EMPLOYEE_IDS below is the single source of truth, matching
scripts/audit_duplicate_employees.py's RECOMMENDED_KEEP with the user's
Ori Mizrahi override applied (keep 119, not 108).

Run backup_before_employee_cleanup.py BEFORE this script. Not optional.

Usage:
    cd backend && python scripts/cleanup_duplicate_employees.py
"""
import csv
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from repositories.digital_twin_repository import DigitalTwinRepository  # noqa: E402
from repositories.employee_repository import EmployeeRepository  # noqa: E402
from repositories.questionnaire_answers_repository import QuestionnaireAnswersRepository  # noqa: E402
from repositories.shift_performance_repository import ShiftPerformanceRepository  # noqa: E402
from repositories.shift_simulation_repository import ShiftSimulationRepository  # noqa: E402
from repositories.shift_submission_batch_repository import ShiftSubmissionBatchRepository  # noqa: E402
from repositories.weekly_schedule_recommendation_repository import WeeklyScheduleRecommendationRepository  # noqa: E402
from repositories.weekly_shift_submission_repository import WeeklyShiftSubmissionRepository  # noqa: E402
from repositories._dynamo_helpers import build_set_update  # noqa: E402
from services import branch_service  # noqa: E402
from services.dynamo_client import get_dynamodb_resource  # noqa: E402
from services.virtual_shift_service import (  # noqa: E402
    COMBINATION_WEIGHTS,
    _branch_shift_type_stats as branch_shift_type_stats,
    _chemistry_percentile_lookup as chemistry_percentile_lookup,
    _combo_chemistry as combo_chemistry,
)
from services import weekly_scheduling_service as scheduling_svc  # noqa: E402
from services import virtual_shift_simulation_service as simulation_svc  # noqa: E402

# Final approved delete set -- 12 employee_ids. "Ori Mizrahi" group keeps
# 119 (branch 2's only Senior Sales Associate) per explicit user override;
# every other group's keep-decision is the audit's original recommendation.
DELETE_EMPLOYEE_IDS = [102, 108, 109, 111, 114, 123, 125, 153, 157, 165, 170, 178]

# Disposable Step 13 manual-verification artifacts referencing deleted IDs
# with no real business value -- delete outright per user's explicit choice.
SIMULATIONS_TO_DELETE = ["sim-0002", "sim-0003"]

# Real generated-schedule-derived records that remain valid after removing
# the deleted employee's assignment -- recalculate, don't delete.
SIMULATIONS_TO_RECOMPUTE = ["sim-0001"]

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]

CSV_TARGETS = {
    "data": {
        "dir": REPO_ROOT / "data",
        "files": ["employees.csv", "employee_digital_twins.csv", "questionnaire_answers.csv", "questionnaire_answers_wide.csv"],
    },
    "backend_uploads": {
        "dir": BACKEND_ROOT / "uploads",
        "files": ["employees.csv", "shifts.csv", "sales.csv", "shift_requests.csv"],
    },
    "new_data": {
        "dir": Path(r"C:\Users\avivma\Desktop\New Data"),
        "files": [
            "employees.csv", "employee_digital_twins.csv", "shifts.csv", "sales.csv",
            "shift_requests.csv", "questionnaire_answers.csv", "questionnaire_answers_wide.csv",
        ],
    },
}


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------------------
# Phase 1: delete employee-owned DynamoDB rows
# ---------------------------------------------------------------------------

def delete_employee_owned_rows():
    log("\n=== Phase 1: delete employee-owned DynamoDB rows ===")
    employee_repo = EmployeeRepository()
    twin_repo = DigitalTwinRepository()
    answers_repo = QuestionnaireAnswersRepository()
    perf_repo = ShiftPerformanceRepository()
    submission_repo = WeeklyShiftSubmissionRepository()

    for employee_id in DELETE_EMPLOYEE_IDS:
        employee = employee_repo.get(employee_id)
        if employee is None:
            log(f"  employee {employee_id}: already deleted, skipping")
            continue

        deleted_answers = len(answers_repo.get_answers(employee_id))
        answers_repo.delete_answers(employee_id)

        deleted_perf = perf_repo.delete_for_employee(employee_id)
        deleted_subs = submission_repo.delete_for_employee(employee_id)

        twin_existed = twin_repo.get(employee_id) is not None
        if twin_existed:
            twin_repo.delete(employee_id)

        employee_repo.delete(employee_id)

        log(
            f"  employee {employee_id} ({employee['full_name']}): deleted -- "
            f"twin={twin_existed}, questionnaire_answers={deleted_answers}, "
            f"shift_performance={deleted_perf}, weekly_shift_submissions={deleted_subs}"
        )


# ---------------------------------------------------------------------------
# Phase 2: recompute ShiftSubmissionBatches aggregates
# ---------------------------------------------------------------------------

def recompute_submission_batches():
    log("\n=== Phase 2: recompute ShiftSubmissionBatches aggregates ===")
    batch_repo = ShiftSubmissionBatchRepository()
    submission_repo = WeeklyShiftSubmissionRepository()
    employee_repo = EmployeeRepository()

    active_employees_by_id = {e["employee_id"]: e for e in employee_repo.list_all() if e.get("status") == "active"}
    all_submissions = submission_repo.list_all()
    table = get_dynamodb_resource().Table(batch_repo.TABLE_NAME)

    for batch in batch_repo.list_all():
        batch_id = batch["batch_id"]
        batch_submissions = [s for s in all_submissions if s.get("batch_id") == batch_id]
        submitted_employee_ids = {s["employee_id"] for s in batch_submissions}

        missing_employee_ids = sorted(set(active_employees_by_id) - submitted_employee_ids)
        missing_employees = [
            {"employee_id": eid, "full_name": active_employees_by_id[eid]["full_name"]}
            for eid in missing_employee_ids
        ]

        availability_summary = {}
        for record in batch_submissions:
            key = f"{record['date']} {record['shift_type']}"
            bucket = availability_summary.setdefault(key, {"available": 0, "unavailable": 0})
            bucket["available" if record["available"] else "unavailable"] += 1

        fields = {
            "total_employees_submitted": len(submitted_employee_ids),
            "stored_count": len(batch_submissions),
            "missing_employees_count": len(missing_employees),
            "missing_employees": missing_employees[:50],
            "availability_summary": availability_summary,
        }
        update_expression, names, values = build_set_update(fields)
        table.update_item(
            Key={"batch_id": batch_id},
            UpdateExpression=update_expression,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
        )
        log(f"  batch {batch_id}: total_employees_submitted={fields['total_employees_submitted']}, missing_employees_count={fields['missing_employees_count']}")


# ---------------------------------------------------------------------------
# Phase 3: recompute WeeklyScheduleRecommendations
# ---------------------------------------------------------------------------

def _recompute_shift_from_snapshots(shift):
    """Recompute one shift's team_score/chemistry_score/reliability_score/
    sales_readiness_score/staffing_status from its REMAINING assigned
    employees' stored twin_snapshot (Step 12's generation-time snapshot --
    intentionally not a live twin lookup, consistent with the Planning
    Engine's own "schedules are frozen at generation time" design).
    """
    picked = shift["assigned_employees"]
    members = [{"employee_id": e["employee_id"], "full_name": e["full_name"], "twin": e["twin_snapshot"]} for e in picked]

    def avg(field):
        values = [m["twin"].get(field) for m in members if m["twin"].get(field) is not None]
        return round(sum(values) / len(values), 2) if values else 0.0

    avg_sales = avg("sales_readiness_score")
    avg_service = avg("customer_service_score")
    avg_reliability = avg("reliability_score")
    avg_teamwork = avg("teamwork_score")
    avg_availability = avg("availability_score")
    weekday = shift["day_of_week"]
    branch_city = branch_service.get_branch_city_map().get(shift["branch_id"], "")
    chemistry_lookup = chemistry_percentile_lookup(branch_city, weekday) if branch_city else {}
    chemistry_score = round(combo_chemistry(members, chemistry_lookup), 2) if members else 0.0

    team_score = round(
        avg_sales * COMBINATION_WEIGHTS["sales_readiness"]
        + avg_service * COMBINATION_WEIGHTS["customer_service"]
        + avg_reliability * COMBINATION_WEIGHTS["reliability"]
        + avg_teamwork * COMBINATION_WEIGHTS["teamwork"]
        + avg_availability * COMBINATION_WEIGHTS["availability_fit"]
        + chemistry_score * COMBINATION_WEIGHTS["chemistry"],
        2,
    ) if members else 0.0

    required = shift["required_employee_count"]
    staffing_status = "full" if len(picked) >= required else ("unfilled" if not picked else "understaffed")

    shift["team_score"] = team_score
    shift["chemistry_score"] = chemistry_score
    shift["reliability_score"] = avg_reliability
    shift["sales_readiness_score"] = avg_sales
    shift["staffing_status"] = staffing_status
    return shift


def _recompute_schedule_aggregates(schedule):
    """Mirrors weekly_scheduling_service._build_schedule's aggregate section
    exactly, applied to the schedule's (already-pruned) shifts list.
    """
    shifts = schedule["shifts"]
    constraints = scheduling_svc._load_scheduling_constraints()
    branch_stats = {
        shift_type: branch_shift_type_stats(schedule["branch_id"], shift_type)
        for shift_type in {"Morning", "Evening"}
    }

    employee_repo = EmployeeRepository()
    digital_twin_repo = DigitalTwinRepository()
    employees_by_id = {e["employee_id"]: e for e in employee_repo.list_all()}
    twins_by_id = {t["employee_id"]: t for t in digital_twin_repo.list_all()}
    active_twins = [t for t in twins_by_id.values() if employees_by_id.get(t["employee_id"], {}).get("status") == "active"]
    population_avg_sales_readiness = (
        sum(t.get("sales_readiness_score", 0) for t in active_twins) / len(active_twins) if active_twins else 0.0
    )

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

    quality_weighted_sum = sum(s["team_score"] * len(s["assigned_employees"]) for s in shifts)
    overall_schedule_score = round(quality_weighted_sum / total_completed, 2) if total_completed else 0.0

    avg_operational_risk = round(
        scheduling_svc._avg([100 - s["reliability_score"] for s in shifts if s["assigned_employees"]]), 2
    )
    understaffed_count = sum(1 for s in shifts if s["staffing_status"] == "understaffed")
    unfilled_count = sum(1 for s in shifts if s["staffing_status"] == "unfilled")

    predicted_weekly_sales_ils = 0.0
    for s in shifts:
        if not s["assigned_employees"]:
            continue
        stats = branch_stats[s["shift_type"]]
        multiplier = (s["sales_readiness_score"] / population_avg_sales_readiness) if population_avg_sales_readiness else 1.0
        predicted_weekly_sales_ils += stats["avg_sales_per_hour"] * stats["avg_hours_per_shift"] * len(s["assigned_employees"]) * multiplier
    predicted_weekly_sales_ils = round(predicted_weekly_sales_ils, 2)

    weekend_days = set(constraints["weekend_days"])
    shift_hours = constraints["shift_hours"]
    week_start_str = schedule["week_start"]
    week_end_str = schedule["week_end"]

    workload_by_employee = {}
    for s in shifts:
        for emp in s["assigned_employees"]:
            eid = emp["employee_id"]
            w = workload_by_employee.setdefault(eid, {
                "employee_id": eid, "full_name": emp["full_name"],
                "assigned_shifts": 0, "estimated_hours": 0,
                "morning_shifts": 0, "evening_shifts": 0, "weekend_shifts": 0,
                "requested_available_shifts": 0,
            })
            w["assigned_shifts"] += 1
            w["estimated_hours"] += shift_hours.get(s["shift_type"], 8)
            if s["shift_type"] == "Morning":
                w["morning_shifts"] += 1
            else:
                w["evening_shifts"] += 1
            if s["day_of_week"] in weekend_days:
                w["weekend_shifts"] += 1

    # Preserve requested_available_shifts / assigned_pct_of_availability from
    # the ORIGINAL employee_workload_summary for employees who are still
    # present (that figure depends on their submissions, not on other
    # employees existing) -- only the deleted employee's own entry is
    # dropped entirely below.
    original_by_id = {w["employee_id"]: w for w in schedule["employee_workload_summary"]}
    employee_workload_summary = []
    overloaded_employees, under_assigned_employees, zero_assigned_employees = [], [], []
    for eid, w in workload_by_employee.items():
        requested = original_by_id.get(eid, {}).get("requested_available_shifts", 0)
        w["requested_available_shifts"] = requested
        w["assigned_pct_of_availability"] = round(w["assigned_shifts"] / requested * 100, 1) if requested else 0.0
        employee_workload_summary.append(w)
        if w["assigned_shifts"] >= constraints["max_shifts_per_week"]:
            overloaded_employees.append(eid)
        if requested > 0 and w["assigned_shifts"] == 0:
            zero_assigned_employees.append(eid)
        elif requested > 0 and 0 < w["assigned_shifts"] < requested * constraints["fairness_under_assigned_ratio"]:
            under_assigned_employees.append(eid)
    employee_workload_summary.sort(key=lambda w: w["employee_id"])

    explanation = (
        f"{schedule['label']}: {total_completed}/{total_required} required positions filled "
        f"({coverage_percentage}% coverage) across {schedule['branch_city']}'s 7-day week, "
        f"overall schedule score {overall_schedule_score}, predicted weekly sales ₪{predicted_weekly_sales_ils:,.0f}, "
        f"average operational risk {avg_operational_risk}. {len(unfilled_shifts)} shift(s) have an unmet staffing gap. "
        f"[Recalculated after duplicate-employee cleanup removed a stale assignment.]"
    )

    return {
        "shifts": shifts,
        "unfilled_shifts": unfilled_shifts,
        "total_required_assignments": total_required,
        "total_completed_assignments": total_completed,
        "coverage_percentage": coverage_percentage,
        "employee_workload_summary": employee_workload_summary,
        "overall_schedule_score": overall_schedule_score,
        "predicted_weekly_sales_ils": predicted_weekly_sales_ils,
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
            "compliance_note": schedule["risk_summary"]["compliance_note"],
        },
        "explanation": explanation,
    }


def recompute_schedule_recommendations():
    log("\n=== Phase 3: recompute WeeklyScheduleRecommendations ===")
    schedule_repo = WeeklyScheduleRecommendationRepository()
    delete_id_set = set(DELETE_EMPLOYEE_IDS)

    for schedule in schedule_repo.list_all():
        referenced = {e["employee_id"] for s in schedule["shifts"] for e in s["assigned_employees"]} & delete_id_set
        if not referenced:
            log(f"  schedule {schedule['schedule_id']}: no deleted employees referenced, skipping")
            continue

        for shift in schedule["shifts"]:
            before = len(shift["assigned_employees"])
            shift["assigned_employees"] = [e for e in shift["assigned_employees"] if e["employee_id"] not in delete_id_set]
            if len(shift["assigned_employees"]) != before:
                _recompute_shift_from_snapshots(shift)

        updates = _recompute_schedule_aggregates(schedule)
        schedule_repo.update(schedule["schedule_id"], updates)
        log(
            f"  schedule {schedule['schedule_id']}: removed {sorted(referenced)}, "
            f"new coverage={updates['coverage_percentage']}%, new score={updates['overall_schedule_score']}"
        )


# ---------------------------------------------------------------------------
# Phase 4: ShiftSimulations -- delete disposable, recompute real
# ---------------------------------------------------------------------------

def clean_shift_simulations():
    log("\n=== Phase 4: ShiftSimulations ===")
    simulation_repo = ShiftSimulationRepository()
    employee_repo = EmployeeRepository()
    digital_twin_repo = DigitalTwinRepository()
    delete_id_set = set(DELETE_EMPLOYEE_IDS)

    for simulation_id in SIMULATIONS_TO_DELETE:
        if simulation_repo.get(simulation_id) is None:
            log(f"  {simulation_id}: already deleted, skipping")
            continue
        simulation_repo.delete(simulation_id)
        log(f"  {simulation_id}: deleted (disposable Step 13 test artifact)")

    for simulation_id in SIMULATIONS_TO_RECOMPUTE:
        record = simulation_repo.get(simulation_id)
        if record is None:
            log(f"  {simulation_id}: not found, skipping")
            continue
        referenced = {a["employee_id"] for s in record["parsed_shifts"] for a in s["assignments"]} & delete_id_set
        if not referenced:
            log(f"  {simulation_id}: no deleted employees referenced, skipping")
            continue

        corrected_shifts = []
        for shift in record["parsed_shifts"]:
            shift = dict(shift)
            shift["assignments"] = [a for a in shift["assignments"] if a["employee_id"] not in delete_id_set]
            corrected_shifts.append(shift)

        outputs = simulation_svc._finalize_simulation(corrected_shifts, employee_repo, digital_twin_repo)
        simulation_repo.update(simulation_id, {"parsed_shifts": corrected_shifts, **outputs})
        log(
            f"  {simulation_id}: removed {sorted(referenced)}, recomputed -- "
            f"new overall_simulation_score={outputs['overall_simulation_score']}"
        )


# ---------------------------------------------------------------------------
# Phase 5: CSV cleanup (data/, backend/uploads/, New Data)
# ---------------------------------------------------------------------------

def _clean_csv_file(path, delete_ids_str):
    if not path.exists():
        log(f"    {path.name}: does not exist, skipping")
        return 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        rows = list(reader)

    if not fieldnames or "employee_id" not in fieldnames:
        log(f"    {path.name}: no employee_id column, skipping")
        return 0

    kept_rows = [r for r in rows if r.get("employee_id") not in delete_ids_str]
    removed = len(rows) - len(kept_rows)
    if removed == 0:
        log(f"    {path.name}: no matching rows, unchanged")
        return 0

    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(kept_rows)
    log(f"    {path.name}: removed {removed} row(s) ({len(rows)} -> {len(kept_rows)})")
    return removed


def clean_csv_files():
    log("\n=== Phase 5: CSV cleanup ===")
    delete_ids_str = {str(i) for i in DELETE_EMPLOYEE_IDS}
    for label, target in CSV_TARGETS.items():
        log(f"  --- {label} ({target['dir']}) ---")
        for filename in target["files"]:
            _clean_csv_file(target["dir"] / filename, delete_ids_str)


# ---------------------------------------------------------------------------
# Phase 6: S3 re-upload of cleaned backend/uploads/*.csv
# ---------------------------------------------------------------------------

def reupload_to_s3():
    log("\n=== Phase 6: re-upload cleaned files to S3 ===")
    from services.s3_data_loader import s3_client, S3_BUCKET_NAME

    for filename in CSV_TARGETS["backend_uploads"]["files"]:
        local_path = CSV_TARGETS["backend_uploads"]["dir"] / filename
        if not local_path.exists():
            log(f"  {filename}: local file missing, skipping upload")
            continue
        s3_key = f"raw/{filename}"
        s3_client.upload_file(str(local_path), S3_BUCKET_NAME, s3_key)
        log(f"  uploaded {local_path} -> s3://{S3_BUCKET_NAME}/{s3_key}")


def main():
    delete_employee_owned_rows()
    recompute_submission_batches()
    recompute_schedule_recommendations()
    clean_shift_simulations()
    clean_csv_files()
    reupload_to_s3()
    log("\nDone.")


if __name__ == "__main__":
    main()
