"""Weekly Shift Submission workflow (Step 11): managers upload a CSV of
employee availability for the upcoming week (employee_id, date, shift_type,
available). Validated rows are stored immediately, but the batch starts
"pending_review" and is NOT used by the Recommendation Engine until a
manager explicitly confirms it (see ShiftSubmissionBatchRepository.confirm
and services/virtual_shift_service.py, which only reads submissions
belonging to a confirmed batch).

Mirrors the validation/idempotency shape already established by
services/weekly_performance_service.py (Step 8) for consistency, applied
to this distinct domain (future availability, not completed-shift history).
"""
import csv
import hashlib
import io
import os
from datetime import date, timedelta

from repositories.employee_repository import EmployeeRepository
from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError
from repositories.shift_submission_batch_repository import ShiftSubmissionBatchRepository
from repositories.weekly_shift_submission_repository import WeeklyShiftSubmissionRepository
from utils.flexible_date import parse_flexible_date

VALID_SHIFT_TYPES = ["Morning", "Evening"]
REQUIRED_COLUMNS = {"employee_id", "date", "shift_type", "available"}
MAX_LISTED_ITEMS = 50  # cap embedded lists on the batch record (DynamoDB item size)

# How many days in the past a Shift Request date may still be accepted.
# During development, historical operational data (e.g. July) is still being
# imported after the fact, so a strict "today or later" rule would reject
# legitimate late uploads -- see services/shift_submission_service.py's
# _validate_rows. Configurable (not hardcoded) so it can be tightened once
# uploads happen close to real time. Future dates are always accepted,
# unaffected by this setting.
SHIFT_REQUEST_MAX_PAST_DAYS = int(os.getenv("SHIFT_REQUEST_MAX_PAST_DAYS", "30"))


class ShiftSubmissionValidationError(Exception):
    def __init__(self, errors):
        self.errors = errors if isinstance(errors, list) else [errors]
        super().__init__("; ".join(str(e) for e in self.errors))


class ShiftSubmissionDuplicateBatchError(Exception):
    def __init__(self, batch_id, uploaded_at):
        self.batch_id = batch_id
        self.uploaded_at = uploaded_at
        super().__init__(f"Batch {batch_id} was already uploaded at {uploaded_at}")


class ShiftSubmissionNotFoundError(Exception):
    pass


class ShiftSubmissionConflictError(Exception):
    pass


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
        raise ShiftSubmissionValidationError("CSV file is empty or has no header row")

    missing_columns = REQUIRED_COLUMNS - set(reader.fieldnames)
    if missing_columns:
        raise ShiftSubmissionValidationError(f"Missing required columns: {sorted(missing_columns)}")

    return list(reader)


def _validate_rows(raw_rows, active_employees_by_id):
    """Structural + row-level validation. Returns (valid_records, row_errors,
    duplicate_count). Nothing is written to DynamoDB here.
    """
    row_errors = []
    duplicate_count = 0
    valid_records = []
    seen_in_file = set()
    today = date.today()
    earliest_allowed_date = today - timedelta(days=SHIFT_REQUEST_MAX_PAST_DAYS)

    for index, row in enumerate(raw_rows, start=2):  # row 1 is the header
        errors = []

        employee_id = None
        try:
            employee_id = int(row["employee_id"])
        except (TypeError, ValueError, KeyError):
            errors.append("employee_id must be an integer")
        else:
            if employee_id not in active_employees_by_id:
                errors.append(f"employee_id {employee_id} is unknown or not an active employee")

        raw_date = (row.get("date") or "").strip()
        try:
            # No upper bound -- a Shift Request is inherently forward-looking,
            # so "plausible" here just means "not stale by more than the
            # configured window." This lets an ambiguous slash-date (e.g.
            # "2/8/2026") resolve to whichever reading is actually a
            # near-term date instead of defaulting to a stale one.
            parsed_date = parse_flexible_date(
                raw_date, is_plausible=lambda d: d >= earliest_allowed_date, reference_date=today,
            )
            if parsed_date < earliest_allowed_date:
                errors.append(
                    f"date {raw_date} is more than {SHIFT_REQUEST_MAX_PAST_DAYS} days in the past"
                )
        except ValueError as exc:
            errors.append(str(exc))

        shift_type = (row.get("shift_type") or "").strip()
        normalized_shift_type = next(
            (s for s in VALID_SHIFT_TYPES if s.lower() == shift_type.lower()), None
        )
        if normalized_shift_type is None:
            errors.append(f"shift_type must be one of {VALID_SHIFT_TYPES}")

        raw_available = row.get("available")
        if raw_available is None or str(raw_available).strip() == "":
            errors.append("available is required")
            available = None
        else:
            available = _parse_bool(raw_available)

        if errors:
            row_errors.append({"row": index, "errors": errors})
            continue

        # Store the normalized ISO date, not whatever string the row used
        # (e.g. "7/21/2026") -- everything downstream (sorting submission
        # dates, the date_shift composite key, week-of-year inference in
        # weekly_scheduling_service.py) assumes YYYY-MM-DD strings.
        normalized_date = parsed_date.isoformat()

        key = (employee_id, normalized_date, normalized_shift_type)
        if key in seen_in_file:
            duplicate_count += 1
            continue
        seen_in_file.add(key)

        valid_records.append({
            "employee_id": employee_id,
            "date": normalized_date,
            "shift_type": normalized_shift_type,
            "available": available,
            "full_name": active_employees_by_id[employee_id]["full_name"],
        })

    return valid_records, row_errors, duplicate_count


def upload_submissions(
    file_bytes,
    filename=None,
    uploaded_by=None,
    employee_repo=None,
    submission_repo=None,
    batch_repo=None,
):
    employee_repo = employee_repo or EmployeeRepository()
    submission_repo = submission_repo or WeeklyShiftSubmissionRepository()
    batch_repo = batch_repo or ShiftSubmissionBatchRepository()

    batch_id = hashlib.sha256(file_bytes).hexdigest()
    existing_batch = batch_repo.get(batch_id)
    if existing_batch is not None:
        raise ShiftSubmissionDuplicateBatchError(batch_id, existing_batch["uploaded_at"])

    raw_rows = _parse_csv_rows(file_bytes)

    active_employees_by_id = {
        e["employee_id"]: e for e in employee_repo.list_all() if e.get("status") == "active"
    }
    valid_records, row_errors, duplicate_count = _validate_rows(raw_rows, active_employees_by_id)

    stored_count = 0
    already_stored_count = 0
    for record in valid_records:
        try:
            submission_repo.create({**record, "batch_id": batch_id})
            stored_count += 1
        except ItemAlreadyExistsError:
            already_stored_count += 1

    submitted_employee_ids = {r["employee_id"] for r in valid_records}
    missing_employee_ids = sorted(set(active_employees_by_id) - submitted_employee_ids)
    missing_employees = [
        {"employee_id": eid, "full_name": active_employees_by_id[eid]["full_name"]}
        for eid in missing_employee_ids
    ]

    availability_summary = {}
    for record in valid_records:
        key = f"{record['date']} {record['shift_type']}"
        bucket = availability_summary.setdefault(key, {"available": 0, "unavailable": 0})
        bucket["available" if record["available"] else "unavailable"] += 1

    weeks = sorted({record["date"] for record in valid_records})

    batch = batch_repo.create({
        "batch_id": batch_id,
        "filename": filename or "unknown.csv",
        "uploaded_by": uploaded_by or "Manager",
        "week": weeks[0] if weeks else None,
        "row_count": len(raw_rows),
        "rows_valid": len(valid_records),
        "rows_invalid": len(row_errors),
        "duplicates_in_file": duplicate_count,
        "duplicates_already_stored": already_stored_count,
        "stored_count": stored_count,
        "total_employees_submitted": len(submitted_employee_ids),
        "missing_employees_count": len(missing_employees),
        "missing_employees": missing_employees[:MAX_LISTED_ITEMS],
        "invalid_rows": row_errors[:MAX_LISTED_ITEMS],
        "availability_summary": availability_summary,
    })

    return batch


def get_batch(batch_id, batch_repo=None):
    batch_repo = batch_repo or ShiftSubmissionBatchRepository()
    batch = batch_repo.get(batch_id)
    if batch is None:
        raise ShiftSubmissionNotFoundError(f"Batch {batch_id} not found")
    return batch


def confirm_batch(batch_id, batch_repo=None):
    batch_repo = batch_repo or ShiftSubmissionBatchRepository()
    try:
        return batch_repo.confirm(batch_id)
    except ItemNotFoundError as exc:
        raise ShiftSubmissionNotFoundError(str(exc)) from exc
    except ItemAlreadyExistsError as exc:
        raise ShiftSubmissionConflictError(str(exc)) from exc


def list_batches(batch_repo=None, submission_repo=None, employee_repo=None):
    """Same batch records as the repository, plus two fields derived here
    (not stored) so the frontend can show a Shift Requests file without
    knowing what a "batch" or "submission" is: `branch_breakdown` (which
    branches this file's submitters actually belong to, and how many per
    branch -- a file can span multiple branches, since upload validates
    against ALL active employees company-wide, not one branch) and
    `request_count` (how many availability rows currently exist for this
    file). Both are cheap to compute here (single scan of each table,
    grouped by batch_id) rather than adding new persisted/denormalized
    fields that could drift from the source rows.
    """
    batch_repo = batch_repo or ShiftSubmissionBatchRepository()
    submission_repo = submission_repo or WeeklyShiftSubmissionRepository()
    employee_repo = employee_repo or EmployeeRepository()

    batches = batch_repo.list_all()
    employees_by_id = {e["employee_id"]: e for e in employee_repo.list_all()}

    rows_by_batch = {}
    for row in submission_repo.list_all():
        rows_by_batch.setdefault(row["batch_id"], []).append(row)

    for batch in batches:
        rows = rows_by_batch.get(batch["batch_id"], [])
        branches = {}
        for row in rows:
            employee = employees_by_id.get(row["employee_id"])
            if employee is None:
                continue
            key = employee.get("branch_id")
            entry = branches.setdefault(key, {
                "branch_id": key,
                "branch_city": employee.get("branch_city"),
                "employee_ids": set(),
            })
            entry["employee_ids"].add(row["employee_id"])

        batch["branch_breakdown"] = sorted(
            [
                {"branch_id": v["branch_id"], "branch_city": v["branch_city"], "employee_count": len(v["employee_ids"])}
                for v in branches.values()
            ],
            key=lambda b: -b["employee_count"],
        )
        batch["request_count"] = len(rows)

    return batches
