"""Weekly completed-shift import: validates a CSV of actual completed
shifts, stores per-employee performance records, recalculates the Digital
Twin of every affected employee by blending observed operational evidence
with each employee's preserved questionnaire baseline, and updates
Employee Chemistry for every coworker pair found sharing a shift this
week (see services/employee_chemistry_service.py). This is the weekly
lifecycle's Digital Twin Update + Employee Chemistry Update steps.

Consistency model
------------------
NOT one global transaction. A weekly file can easily span dozens of
employees, and summing each employee's new ShiftPerformance rows plus a
DigitalTwins update across all of them would blow past DynamoDB's
TransactWriteItems item cap. Instead:

- Strong atomicity PER EMPLOYEE: all of one employee's new shift records
  for this import + their recalculated Digital Twin update happen in a
  single TransactWriteItems call, so an employee can never end up with
  partially-written shifts or a stale/inconsistent twin.
- Best-effort completion ACROSS employees: one employee's transaction
  failing (e.g. a concurrent recalculation racing on the same twin) is
  recorded in the batch report and does not block or roll back any other
  employee's already-successful transaction.
- The whole-file duplicate guard (ImportBatches, keyed by a SHA-256
  checksum of the raw upload) is written only after every employee has
  been attempted, so a run that crashes partway through never registers a
  checksum and can be safely retried without being falsely rejected as a
  duplicate.

Direct boto3 access is confined to _persist_employee_batch(), the one
place a TransactWriteItems call is required; everything else goes through
the repository layer.
"""
import csv
import hashlib
import io
from datetime import datetime, timezone

from botocore.exceptions import ClientError

from repositories._dynamo_helpers import build_set_update
from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.employee_repository import EmployeeRepository
from repositories.import_batch_repository import ImportBatchRepository
from repositories.scoring_config_repository import ScoringConfigRepository
from repositories.shift_performance_repository import ShiftPerformanceRepository
from services import branch_service
from services import employee_chemistry_service
from services.dynamo_client import get_dynamodb_client
from services.twin_scoring import (
    OPERATIONAL_CATEGORIES,
    blend_score,
    compute_confidence,
    compute_observed_category_scores,
    compute_operational_weight,
    compute_overall_score,
)
from utils.dynamo_serialization import to_dynamo
from utils.flexible_date import parse_flexible_date

REQUIRED_COLUMNS = {
    "shift_id", "employee_id", "branch_id", "date", "shift_type",
    "hours_worked", "total_sales_ils", "gross_profit_ils",
}
VALID_SHIFT_TYPES = {"Morning", "Evening"}
MAX_HOURS_WORKED = 16.0

TWIN_SUMMARY_FIELDS = [
    "sales_readiness_score", "reliability_score", "customer_service_score",
    "overall_twin_score", "profile_confidence",
]


def _twin_score_snapshot(twin):
    return {field: twin.get(field) for field in TWIN_SUMMARY_FIELDS}


ALL_TWIN_CATEGORIES = [
    "sales_readiness", "customer_service", "reliability", "teamwork",
    "initiative", "availability", "retention_intent", "physical_readiness",
]


class WeeklyPerformanceValidationError(Exception):
    """Request failed validation. Callers should respond 400. Nothing is
    written to DynamoDB when this is raised.
    """

    def __init__(self, errors):
        self.errors = errors if isinstance(errors, list) else [errors]
        super().__init__("; ".join(str(e) for e in self.errors))


class WeeklyPerformanceDuplicateBatchError(Exception):
    """This exact file was already imported. Callers should respond 409."""

    def __init__(self, batch_id, processed_at):
        self.batch_id = batch_id
        self.processed_at = processed_at
        super().__init__(
            f"Batch {batch_id} was already imported at {processed_at}")


def _parse_bool(value):
    if isinstance(value, bool):
        return value
    if value is None or str(value).strip() == "":
        return False
    return str(value).strip().lower() in {"true", "1", "yes"}


def _parse_csv_rows(file_bytes):
    text = file_bytes.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise WeeklyPerformanceValidationError(
            "CSV file is empty or has no header row")

    missing_columns = REQUIRED_COLUMNS - set(reader.fieldnames)
    if missing_columns:
        raise WeeklyPerformanceValidationError(
            f"Missing required columns: {sorted(missing_columns)}")

    return list(reader)


def _validate_and_normalize_rows(raw_rows, employee_repo, shift_performance_repo):
    """Structural + row-level validation. Returns (valid_records, row_errors,
    duplicate_count). Nothing is written to DynamoDB here.
    """
    row_errors = []
    duplicate_count = 0
    valid_records = []
    seen_in_file = set()
    today = datetime.now(timezone.utc).date()

    known_employee_ids = {e["employee_id"] for e in employee_repo.list_all()}
    branch_cities = branch_service.get_branch_city_map()

    for index, row in enumerate(raw_rows, start=2):  # row 1 is the header
        errors = []

        try:
            shift_id = int(row["shift_id"])
        except (TypeError, ValueError, KeyError):
            errors.append("shift_id must be an integer")
            shift_id = None

        try:
            employee_id = int(row["employee_id"])
        except (TypeError, ValueError, KeyError):
            errors.append("employee_id must be an integer")
            employee_id = None
        else:
            if employee_id not in known_employee_ids:
                errors.append(
                    f"unknown employee_id {employee_id} -- employees must already exist")

        branch_id = None
        try:
            branch_id = int(row["branch_id"])
        except (TypeError, ValueError, KeyError):
            errors.append("branch_id must be an integer")
        else:
            if branch_id not in branch_cities:
                errors.append(f"branch_id {branch_id} does not exist")

        raw_date = (row.get("date") or "").strip()
        parsed_date = None
        try:
            # No lower bound here -- a completed-shift import can legitimately
            # reference an old shift, so "plausible" just means "not in the
            # future." This lets an ambiguous slash-date resolve to whichever
            # reading isn't a future date instead of defaulting blindly.
            parsed_date = parse_flexible_date(raw_date, is_plausible=lambda d: d <= today, reference_date=today)
            if parsed_date > today:
                errors.append(
                    f"date {raw_date} is in the future -- only completed shifts can be imported")
        except ValueError as exc:
            errors.append(str(exc))

        shift_type = (row.get("shift_type") or "").strip()
        if shift_type not in VALID_SHIFT_TYPES:
            errors.append(
                f"shift_type must be one of {sorted(VALID_SHIFT_TYPES)}")

        hours_worked = None
        try:
            hours_worked = float(row["hours_worked"])
            if not (0 < hours_worked <= MAX_HOURS_WORKED):
                errors.append(
                    f"hours_worked must be greater than 0 and at most {MAX_HOURS_WORKED}")
        except (TypeError, ValueError, KeyError):
            errors.append("hours_worked must be numeric")

        total_sales_ils = None
        try:
            total_sales_ils = float(row["total_sales_ils"])
            if total_sales_ils < 0:
                errors.append("total_sales_ils cannot be negative")
        except (TypeError, ValueError, KeyError):
            errors.append("total_sales_ils must be numeric")

        gross_profit_ils = None
        try:
            gross_profit_ils = float(row["gross_profit_ils"])
            if gross_profit_ils < 0:
                errors.append("gross_profit_ils cannot be negative")
            elif total_sales_ils is not None and gross_profit_ils > total_sales_ils:
                errors.append("gross_profit_ils cannot exceed total_sales_ils")
        except (TypeError, ValueError, KeyError):
            errors.append("gross_profit_ils must be numeric")

        cash_issue = _parse_bool(row.get("cash_issue"))

        if errors:
            row_errors.append({"row": index, "errors": errors})
            continue

        record_key = (employee_id, shift_id)
        if record_key in seen_in_file:
            duplicate_count += 1
            continue
        seen_in_file.add(record_key)

        if shift_performance_repo.exists(employee_id, shift_id):
            duplicate_count += 1
            continue

        valid_records.append({
            "employee_id": employee_id,
            "shift_id": shift_id,
            "branch_id": branch_id,
            # Normalized ISO, not whatever string the row used (e.g.
            # "7/13/2026") -- downstream consumers (employee_chemistry_
            # service's per-weekday grouping, any future date.fromisoformat
            # on stored ShiftPerformance rows) assume YYYY-MM-DD strings.
            "date": parsed_date.isoformat(),
            "shift_type": shift_type,
            "hours_worked": hours_worked,
            "total_sales_ils": total_sales_ils,
            "gross_profit_ils": gross_profit_ils,
            "cash_issue": cash_issue,
        })

    return valid_records, row_errors, duplicate_count


def _persist_employee_batch(
    employee_id,
    new_records,
    scoring_config,
    batch_id,
    employee_repo,
    shift_performance_repo,
    digital_twin_repo,
):
    """One atomic TransactWriteItems for a single employee: all of their new
    ShiftPerformance rows from this import, plus their recalculated Digital
    Twin. Returns (before, after) -- small snapshots (TWIN_SUMMARY_FIELDS)
    of the twin immediately before and after this update, reusing the same
    twin objects this function already loads/writes rather than re-reading.
    """
    current_twin = digital_twin_repo.get(employee_id)
    if current_twin is None:
        raise WeeklyPerformanceValidationError(
            f"No Digital Twin exists for employee {employee_id}; cannot recalculate"
        )
    before_snapshot = _twin_score_snapshot(current_twin)

    # Preserve the baseline the FIRST time this employee is ever
    # recalculated (the currently-stored score, whether questionnaire-
    # derived from onboarding or migrated, becomes the fixed baseline that
    # all future weekly recalculations blend from -- never overwritten
    # again after this).
    baseline_updates = {}
    baseline_scores = {}
    for category in OPERATIONAL_CATEGORIES:
        field = f"baseline_{category}_score"
        if field in current_twin:
            baseline_scores[category] = current_twin[field]
        else:
            baseline_scores[category] = current_twin[f"{category}_score"]
            baseline_updates[field] = baseline_scores[category]

    all_history = shift_performance_repo.get_for_employee(
        employee_id) + new_records
    observed_scores = compute_observed_category_scores(all_history)

    old_completed_shifts = current_twin.get("completed_shifts_total", 0)
    new_completed_shifts = old_completed_shifts + len(new_records)
    operational_weight = compute_operational_weight(new_completed_shifts)

    # start from current, only overwrite evidence-backed ones
    new_category_scores = dict(current_twin)
    for category in OPERATIONAL_CATEGORIES:
        new_category_scores[f"{category}_score"] = blend_score(
            baseline_scores[category], observed_scores[category], operational_weight
        )

    category_scores_by_bare_name = {
        category: new_category_scores[f"{category}_score"] for category in ALL_TWIN_CATEGORIES
    }
    overall_score = compute_overall_score(
        category_scores_by_bare_name, scoring_config)
    new_confidence = compute_confidence(new_completed_shifts)

    now = datetime.now(timezone.utc).isoformat()
    today_str = datetime.now(timezone.utc).date().isoformat()
    old_twin_version = current_twin.get("twin_version", 1)

    twin_update_fields = dict(baseline_updates)
    for category in OPERATIONAL_CATEGORIES:
        twin_update_fields[f"{category}_score"] = new_category_scores[f"{category}_score"]
    twin_update_fields.update({
        "overall_twin_score": overall_score,
        "profile_confidence": new_confidence,
        "completed_shifts_total": new_completed_shifts,
        "twin_version": old_twin_version + 1,
        "last_updated": today_str,
        "updated_at": now,
    })

    update_expression, names, values = build_set_update(twin_update_fields)

    transact_items = []
    for record in new_records:
        item = dict(record)
        item["batch_id"] = batch_id
        item["imported_at"] = now
        transact_items.append({
            "Put": {
                "TableName": shift_performance_repo.table_name,
                "Item": to_dynamo(item),
                "ConditionExpression": "attribute_not_exists(shift_id)",
            }
        })

    values[":old_twin_version"] = to_dynamo(old_twin_version)
    transact_items.append({
        "Update": {
            "TableName": digital_twin_repo.table_name,
            "Key": to_dynamo({"employee_id": employee_id}),
            "UpdateExpression": update_expression,
            "ConditionExpression": (
                "attribute_exists(employee_id) AND twin_version = :old_twin_version"
            ),
            "ExpressionAttributeNames": names,
            "ExpressionAttributeValues": values,
        }
    })

    client = get_dynamodb_client()
    try:
        client.transact_write_items(TransactItems=transact_items)
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "TransactionCanceledException":
            raise WeeklyPerformanceValidationError(
                f"Could not persist performance data for employee {employee_id}: "
                "a shift record or the twin changed concurrently. No partial data was written."
            ) from exc
        raise

    updated = digital_twin_repo.get(employee_id)
    return before_snapshot, _twin_score_snapshot(updated)


def import_weekly_performance(
    file_bytes,
    employee_repo=None,
    shift_performance_repo=None,
    digital_twin_repo=None,
    scoring_config_repo=None,
    import_batch_repo=None,
):
    employee_repo = employee_repo or EmployeeRepository()
    shift_performance_repo = shift_performance_repo or ShiftPerformanceRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()
    scoring_config_repo = scoring_config_repo or ScoringConfigRepository()
    import_batch_repo = import_batch_repo or ImportBatchRepository()

    batch_id = hashlib.sha256(file_bytes).hexdigest()

    existing_batch = import_batch_repo.get(batch_id)
    if existing_batch is not None:
        raise WeeklyPerformanceDuplicateBatchError(
            batch_id, existing_batch["processed_at"])

    raw_rows = _parse_csv_rows(file_bytes)
    valid_records, row_errors, duplicate_count = _validate_and_normalize_rows(
        raw_rows, employee_repo, shift_performance_repo
    )

    scoring_config = scoring_config_repo.get_current()
    if scoring_config is None and valid_records:
        raise WeeklyPerformanceValidationError(
            "No ScoringConfig is configured; cannot recalculate Digital Twins")

    records_by_employee = {}
    for record in valid_records:
        records_by_employee.setdefault(
            record["employee_id"], []).append(record)

    twins_updated = 0
    employee_errors = []
    affected_employee_ids = []
    twin_update_summary = []

    for employee_id, records in records_by_employee.items():
        try:
            before, after = _persist_employee_batch(
                employee_id=employee_id,
                new_records=records,
                scoring_config=scoring_config,
                batch_id=batch_id,
                employee_repo=employee_repo,
                shift_performance_repo=shift_performance_repo,
                digital_twin_repo=digital_twin_repo,
            )
            twins_updated += 1
            affected_employee_ids.append(employee_id)
            twin_update_summary.append({
                "employee_id": employee_id,
                "before": before,
                "after": after,
            })
        except WeeklyPerformanceValidationError as exc:
            employee_errors.append(
                {"employee_id": employee_id, "errors": exc.errors})
        except Exception as exc:  # noqa: BLE001 -- one employee's unexpected
            # failure must never abort the rest of the batch; it's recorded
            # and processing continues with the next employee.
            employee_errors.append(
                {"employee_id": employee_id, "errors": [str(exc)]})

    # Employee Chemistry Update -- the weekly lifecycle's step after Digital
    # Twin Update. Operates on the shift-level facts (who worked together),
    # independent of whether any one employee's twin recalculation above
    # succeeded -- a shared shift happened regardless. Never re-reads the
    # historical dataset; only adds this week's contribution to each
    # coworker pair's persisted running totals.
    chemistry_result = {"pairs_updated": 0}
    if valid_records:
        branch_cities = branch_service.get_branch_city_map()
        chemistry_result = employee_chemistry_service.update_from_completed_week(
            valid_records, branch_cities)

    rows_processed = sum(
        len(records) for employee_id, records in records_by_employee.items()
        if not any(e["employee_id"] == employee_id for e in employee_errors)
    )
    rows_rejected = len(row_errors) + sum(
        len(records) for employee_id, records in records_by_employee.items()
        if any(e["employee_id"] == employee_id for e in employee_errors)
    )

    summary = {
        "status": "completed",
        "batch_id": batch_id,
        "rows_received": len(raw_rows),
        "rows_processed": rows_processed,
        "rows_rejected": rows_rejected,
        "employees_affected": len(records_by_employee),
        "twins_updated": twins_updated,
        "chemistry_pairs_updated": chemistry_result["pairs_updated"],
        "duplicates_skipped": duplicate_count,
        "errors": [
            *[{"row": e["row"], "errors": e["errors"]} for e in row_errors],
            *[{"employee_id": e["employee_id"], "errors": e["errors"]}
                for e in employee_errors],
        ],
        # Additive, backward-compatible fields (dev-tooling support -- see
        # DevWeeklyPerformanceImport.jsx): only employees whose twin was
        # actually persisted successfully appear here, never ones from
        # row_errors/employee_errors.
        "affected_employee_ids": affected_employee_ids,
        "twin_update_summary": twin_update_summary,
    }

    import_batch_repo.create({
        "batch_id": batch_id,
        "rows_received": summary["rows_received"],
        "rows_processed": summary["rows_processed"],
        "rows_rejected": summary["rows_rejected"],
        "employees_affected": summary["employees_affected"],
        "twins_updated": summary["twins_updated"],
        "duplicates_skipped": summary["duplicates_skipped"],
    })

    return summary
