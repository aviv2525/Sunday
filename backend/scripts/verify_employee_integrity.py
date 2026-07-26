"""Employee data-integrity gate. Recursively scans:

- Every CSV file under data/, backend/uploads/, and the external "New Data"
  staging folder.
- Every JSON/config file under backend/config/ (and, defensively, any
  literal employee_id reference to a known-deleted ID inside backend/
  tests/*.py and backend/scripts/*.py -- test fixtures use a disjoint
  synthetic ID range, so this should always be empty, but it's cheap to
  check rather than assume).
- Every DynamoDB Local table (field-name-aware, see find_ids_anywhere --
  a blind "any equal integer" scan produces false positives against
  unrelated numeric fields like completed_shifts_total).

FAILS (non-zero exit code, issues printed) if it finds:
- duplicate normalized full_name across active employee-defining data
- orphan employee_id references (an ID used but not defined in the
  corresponding employee roster)
- any of DELETED_EMPLOYEE_IDS anywhere, nested or top-level
- employee_id / employee_name mismatches (a stored name that doesn't match
  the current Employees record for that ID)

backend/backups/ is intentionally excluded -- it holds the pre-cleanup
snapshot on purpose and would otherwise produce expected "failures".

Usage:
    cd backend && python scripts/verify_employee_integrity.py
"""
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.dynamo_client import get_dynamodb_client, get_dynamodb_resource  # noqa: E402
from utils.dynamo_serialization import from_dynamo  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]

# The 12 employee_ids removed by scripts/cleanup_duplicate_employees.py.
# Kept as an explicit literal (not re-derived) so this gate still catches a
# regression even if the cleanup script is later changed or re-run oddly.
DELETED_EMPLOYEE_IDS = {102, 108, 109, 111, 114, 123, 125, 153, 157, 165, 170, 178}

CSV_ROOTS = {
    "data": REPO_ROOT / "data",
    "backend_uploads": BACKEND_ROOT / "uploads",
    "new_data": Path(r"C:\Users\avivma\Desktop\New Data"),
}

EMPLOYEE_NAME_FIELD_CANDIDATES = ["full_name", "employee_name"]

DYNAMO_TABLES = [
    "Employees", "QuestionnaireAnswers", "DigitalTwins", "ShiftPerformance",
    "ImportBatches", "WeeklyShiftSubmissions", "ShiftSubmissionBatches",
    "WeeklySchedulingCycles", "WeeklyScheduleRecommendations", "ShiftSimulations",
]

issues = []


def fail(category, detail):
    issues.append((category, detail))


def normalize(name):
    return re.sub(r"\s+", " ", name.strip()).lower()


# ---------------------------------------------------------------------------
# CSV scan
# ---------------------------------------------------------------------------

def _read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return reader.fieldnames or [], list(reader)


def scan_csv_roots():
    print("=== Scanning CSV files ===")
    for label, root in CSV_ROOTS.items():
        if not root.exists():
            print(f"  {label}: directory not found, skipping")
            continue

        roster_by_id = {}
        employees_path = root / "employees.csv"
        if employees_path.exists():
            fieldnames, rows = _read_csv(employees_path)
            name_groups = defaultdict(list)
            for row in rows:
                eid = row.get("employee_id")
                name = row.get("full_name", "")
                roster_by_id[eid] = name
                name_groups[normalize(name)].append(eid)
                if eid and int(eid) in DELETED_EMPLOYEE_IDS:
                    fail("deleted_id_in_csv", f"{label}/employees.csv: employee_id {eid} ({name}) still present")
            for norm_name, ids in name_groups.items():
                if len(ids) > 1:
                    fail("duplicate_full_name", f"{label}/employees.csv: {norm_name!r} appears for ids {ids}")

        for csv_path in sorted(root.glob("*.csv")):
            if csv_path.name == "employees.csv":
                continue
            fieldnames, rows = _read_csv(csv_path)
            if "employee_id" not in fieldnames:
                continue
            for row in rows:
                eid = row.get("employee_id")
                if not eid:
                    continue
                if int(eid) in DELETED_EMPLOYEE_IDS:
                    fail("deleted_id_in_csv", f"{label}/{csv_path.name}: references deleted employee_id {eid}")
                elif roster_by_id and eid not in roster_by_id:
                    fail("orphan_employee_id", f"{label}/{csv_path.name}: employee_id {eid} not in {label}/employees.csv roster")
                elif roster_by_id:
                    for name_field in EMPLOYEE_NAME_FIELD_CANDIDATES:
                        if name_field in fieldnames and row.get(name_field) and row[name_field] != roster_by_id[eid]:
                            fail(
                                "name_mismatch",
                                f"{label}/{csv_path.name}: employee_id {eid} has {name_field}={row[name_field]!r}, "
                                f"roster says {roster_by_id[eid]!r}",
                            )
        print(f"  {label}: scanned")


# ---------------------------------------------------------------------------
# JSON/config + defensive source scan
# ---------------------------------------------------------------------------

def scan_config_and_source():
    print("\n=== Scanning JSON/config files ===")
    config_dir = BACKEND_ROOT / "config"
    for json_path in sorted(config_dir.glob("*.json")) if config_dir.exists() else []:
        text = json_path.read_text(encoding="utf-8")
        for deleted_id in DELETED_EMPLOYEE_IDS:
            if re.search(rf'"employee_id"\s*:\s*{deleted_id}\b', text):
                fail("deleted_id_in_config", f"{json_path.relative_to(BACKEND_ROOT)}: references employee_id {deleted_id}")
    print(f"  {config_dir}: scanned")

    print("\n=== Defensive scan: backend/tests, backend/scripts source for literal deleted-ID refs ===")
    skip_files = {"audit_duplicate_employees.py", "cleanup_duplicate_employees.py", "verify_employee_integrity.py", "backup_before_employee_cleanup.py"}
    for py_dir in [BACKEND_ROOT / "tests", BACKEND_ROOT / "scripts"]:
        for py_path in sorted(py_dir.glob("*.py")):
            if py_path.name in skip_files:
                continue
            text = py_path.read_text(encoding="utf-8")
            for deleted_id in DELETED_EMPLOYEE_IDS:
                if re.search(rf'\b{deleted_id}\b', text):
                    fail("deleted_id_in_source", f"{py_path.relative_to(BACKEND_ROOT)}: literal reference to {deleted_id} (verify it's coincidental, e.g. a count/score, not an employee_id)")
    print("  backend/tests, backend/scripts: scanned")


# ---------------------------------------------------------------------------
# DynamoDB scan (field-name-aware, mirrors audit_duplicate_employees.py)
# ---------------------------------------------------------------------------

def _as_id(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


DIRECT_ID_KEYS = {"employee_id", "suggested_employee_id"}
ID_LIST_KEY_SUFFIX = "_employee_ids"
ID_KEYED_DICT_KEYS = {"twin_snapshot"}
ID_VALUED_DICT_KEYS = {"applied_corrections"}


def find_ids_anywhere(obj, target_ids, path=""):
    found = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            child_path = f"{path}.{key}" if path else key
            if key in DIRECT_ID_KEYS:
                match = _as_id(value)
                if match is not None and match in target_ids:
                    found.append((child_path, match))
            elif key.endswith(ID_LIST_KEY_SUFFIX) and isinstance(value, list):
                for i, v in enumerate(value):
                    match = _as_id(v)
                    if match is not None and match in target_ids:
                        found.append((f"{child_path}[{i}]", match))
            elif key in ID_KEYED_DICT_KEYS and isinstance(value, dict):
                for id_key in value:
                    match = _as_id(id_key)
                    if match is not None and match in target_ids:
                        found.append((f"{child_path}.{{key:{id_key}}}", match))
            elif key in ID_VALUED_DICT_KEYS and isinstance(value, dict):
                for row_key, id_value in value.items():
                    match = _as_id(id_value)
                    if match is not None and match in target_ids:
                        found.append((f"{child_path}.{row_key}", match))
            else:
                found.extend(find_ids_anywhere(value, target_ids, child_path))
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            found.extend(find_ids_anywhere(value, target_ids, f"{path}[{i}]"))
    return found


def scan_all(table_name):
    resource = get_dynamodb_resource()
    table = resource.Table(table_name)
    items = []
    kwargs = {}
    while True:
        response = table.scan(**kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        kwargs["ExclusiveStartKey"] = last_key
    return [from_dynamo(item) for item in items]


def _find_name_fields(obj, path=""):
    """Yield (path, employee_id, name) for every {employee_id, full_name}
    or {employee_id, employee_name} pair found anywhere in obj.
    """
    results = []
    if isinstance(obj, dict):
        eid = _as_id(obj.get("employee_id"))
        if eid is not None:
            for name_field in EMPLOYEE_NAME_FIELD_CANDIDATES:
                if name_field in obj and isinstance(obj[name_field], str):
                    results.append((path, eid, obj[name_field]))
        for key, value in obj.items():
            results.extend(_find_name_fields(value, f"{path}.{key}" if path else key))
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            results.extend(_find_name_fields(value, f"{path}[{i}]"))
    return results


def scan_dynamodb():
    print("\n=== Scanning DynamoDB Local tables ===")
    client = get_dynamodb_client()
    try:
        client.list_tables(Limit=1)
    except Exception as exc:
        fail("dynamodb_unreachable", str(exc))
        return

    employees = scan_all("Employees")
    employees_by_id = {e["employee_id"]: e for e in employees}

    name_groups = defaultdict(list)
    for e in employees:
        name_groups[normalize(e["full_name"])].append(e["employee_id"])
        if e["employee_id"] in DELETED_EMPLOYEE_IDS:
            fail("deleted_id_in_dynamodb", f"Employees: employee_id {e['employee_id']} still present")

    seen_ids = set()
    for e in employees:
        if e["employee_id"] in seen_ids:
            fail("duplicate_employee_id", f"Employees: employee_id {e['employee_id']} appears more than once")
        seen_ids.add(e["employee_id"])

    for norm_name, ids in name_groups.items():
        if len(ids) > 1:
            fail("duplicate_full_name", f"Employees: {norm_name!r} appears for ids {ids}")

    digital_twins = []
    for table_name in DYNAMO_TABLES:
        try:
            items = scan_all(table_name)
        except Exception as exc:
            fail("table_scan_error", f"{table_name}: {exc}")
            continue

        if table_name == "DigitalTwins":
            digital_twins = items

        for item in items:
            item_key = item.get("employee_id") or item.get("schedule_id") or item.get("simulation_id") or item.get("scheduling_cycle_id") or item.get("batch_id")

            matches = find_ids_anywhere(item, DELETED_EMPLOYEE_IDS)
            for path, matched_id in matches:
                fail("deleted_id_in_dynamodb", f"{table_name}[{item_key}].{path} = {matched_id}")

            for path, eid, name in _find_name_fields(item):
                current = employees_by_id.get(eid)
                if current is None:
                    if eid not in DELETED_EMPLOYEE_IDS:
                        fail("orphan_employee_id", f"{table_name}[{item_key}].{path}: employee_id {eid} does not exist (and is not a known-deleted id)")
                    continue
                if current["full_name"] != name:
                    fail("name_mismatch", f"{table_name}[{item_key}].{path}: stored name {name!r} != current {current['full_name']!r} for employee_id {eid}")

        print(f"  {table_name}: {len(items)} item(s) scanned")

    print("\n=== Twin/Employee cross-consistency ===")
    twin_employee_ids = {t["employee_id"] for t in digital_twins}
    for twin in digital_twins:
        if twin["employee_id"] not in employees_by_id:
            fail("orphan_digital_twin", f"DigitalTwins: twin for employee_id {twin['employee_id']} has no matching Employees record")

    # An employee legitimately has no twin only while still mid-onboarding
    # (onboarding_status == "pending_questionnaire") -- everyone past that
    # point (Step 7's atomic questionnaire+twin transaction, or migrated
    # from the original dataset) must have one.
    missing_twin_count = 0
    for e in employees_by_id.values():
        if e["employee_id"] in twin_employee_ids:
            continue
        if e.get("onboarding_status") == "pending_questionnaire":
            continue
        fail("employee_missing_twin", f"Employees: employee_id {e['employee_id']} ({e['full_name']}, onboarding_status={e.get('onboarding_status')!r}) has no DigitalTwin")
        missing_twin_count += 1
    print(f"  {len(digital_twins)} twins, {len(employees_by_id)} employees, {missing_twin_count} unexpectedly missing a twin")


def main():
    scan_csv_roots()
    scan_config_and_source()
    scan_dynamodb()

    print("\n" + "=" * 70)
    if issues:
        print(f"FAIL: {len(issues)} issue(s) found")
        print("=" * 70)
        by_category = defaultdict(list)
        for category, detail in issues:
            by_category[category].append(detail)
        for category, details in sorted(by_category.items()):
            print(f"\n[{category}] ({len(details)})")
            for detail in details[:20]:
                print(f"  - {detail}")
            if len(details) > 20:
                print(f"  ... and {len(details) - 20} more")
        sys.exit(1)
    else:
        print("PASS: no integrity issues found")
        print("=" * 70)
        sys.exit(0)


if __name__ == "__main__":
    main()
