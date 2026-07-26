"""Read-only audit for the duplicate-employee cleanup (paused feature work).

Does NOT modify any data. Scans:
1. The Employees table for duplicate normalized full_name groups, and
   recommends which employee_id to keep per group.
2. Every other DynamoDB table for any occurrence (top-level or nested,
   anywhere in the item) of a candidate-for-deletion employee_id, so the
   full blast radius is known before anything is deleted.

Usage:
    cd backend && python scripts/audit_duplicate_employees.py
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.dynamo_client import get_dynamodb_client, get_dynamodb_resource  # noqa: E402
from utils.dynamo_serialization import from_dynamo  # noqa: E402

TABLES_TO_SCAN = [
    "Employees", "QuestionnaireAnswers", "DigitalTwins", "ShiftPerformance",
    "ImportBatches", "WeeklyShiftSubmissions", "ShiftSubmissionBatches",
    "WeeklySchedulingCycles", "WeeklyScheduleRecommendations", "ShiftSimulations",
]


def normalize(name):
    return re.sub(r"\s+", " ", name.strip()).lower()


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


def _as_id(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


# Field-name allowlist: only these mean "this integer IS an employee_id" --
# a blind "any integer that happens to equal a candidate ID" scan produces
# false positives against unrelated numeric fields (e.g. DigitalTwins'
# completed_shifts_total, units_sold_total can coincidentally equal a real
# employee_id). Every field name below was found by inspecting the actual
# schemas produced by this project's services (Step 6-13).
DIRECT_ID_KEYS = {"employee_id", "suggested_employee_id"}
ID_LIST_KEY_SUFFIX = "_employee_ids"  # overloaded_employee_ids, under_assigned_employee_ids, zero_assigned_employee_ids
ID_KEYED_DICT_KEYS = {"twin_snapshot"}  # keys are employee_id strings, e.g. {"108": {...}}
ID_VALUED_DICT_KEYS = {"applied_corrections"}  # keys are CSV row numbers, values are employee_id


def find_ids_anywhere(obj, target_ids, path=""):
    """Recursively, field-name-aware search for any of target_ids appearing
    as an actual employee-identity reference (see allowlists above), not
    merely as a coincidentally-equal integer in an unrelated field. Returns
    a list of (path, matched_id) tuples.
    """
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


def find_duplicate_groups(employees):
    groups = defaultdict(list)
    for e in employees:
        groups[normalize(e["full_name"])].append(e)
    return {name: sorted(emps, key=lambda e: e["employee_id"]) for name, emps in groups.items() if len(emps) > 1}


# Recommended employee_id to KEEP per duplicate name group -- see the audit
# report text for the full justification (Branch Manager/Shift Manager
# preservation, active-over-inactive, unique-role-at-branch coverage,
# lower employee_id as a last-resort tiebreak). Every other member of the
# group is a deletion candidate. This mapping is the single source of
# truth the eventual cleanup migration will consume once approved.
RECOMMENDED_KEEP = {
    "ben azulay": 146,      # Shift Manager kept over redundant Sales Associate
    "eden cohen": 135,      # branch 4 has only 2 VMs (this is one); branch 8 has 4
    "hila harari": 179,     # active kept over inactive
    "itay bar": 155,        # branch 6's only Senior Sales Associate, longer tenure
    "lior klein": 101,      # branch 1's sole Branch Manager -- must keep
    "ori cohen": 110,       # branch 2's sole Branch Manager, active over inactive
    "ori mizrahi": 119,     # USER OVERRIDE: keep branch 2's only Senior Sales Associate;
                            # branch 2 is already losing the most people across other groups
    "ron mor": 112,         # branch 2's only Cashier; other is a redundant 2nd VM
    "roni cohen": 156,      # identical role/branch/status -- lower employee_id
    "shani ben david": 159,  # branch 6's only Cashier; other is a redundant 3rd VM
    "tom cohen": 151,       # active kept over inactive (even though inactive held Shift Manager)
}


def main():
    client = get_dynamodb_client()
    try:
        client.list_tables(Limit=1)
    except Exception as exc:
        print(f"DynamoDB Local is not reachable: {exc}")
        sys.exit(1)

    employees = scan_all("Employees")
    dup_groups = find_duplicate_groups(employees)

    print("=" * 70)
    print(f"DUPLICATE NAME GROUPS: {len(dup_groups)} (of {len(employees)} total employees)")
    print("=" * 70)

    delete_ids = []
    for name, emps in sorted(dup_groups.items()):
        keep_id = RECOMMENDED_KEEP.get(name)
        print(f"\n--- {name} (keep {keep_id}) ---")
        for e in emps:
            decision = "KEEP" if e["employee_id"] == keep_id else "DELETE"
            if decision == "DELETE":
                delete_ids.append(e["employee_id"])
            print(
                f"  [{decision:<6}] id={e['employee_id']:<4} role={e['role']:<22} branch={e['branch_id']} "
                f"status={e['status']:<9} tenure={e.get('tenure_months')}"
            )

    missing_decisions = set(dup_groups) - set(RECOMMENDED_KEEP)
    if missing_decisions:
        print(f"\nWARNING: no keep-decision recorded for groups: {sorted(missing_decisions)}")

    print(f"\nTOTAL PROPOSED FOR DELETION: {len(delete_ids)} -> {sorted(delete_ids)}")

    print("\n" + "=" * 70)
    print(f"BLAST-RADIUS SCAN: occurrences of the {len(delete_ids)} DELETION-CANDIDATE IDs only")
    print("(field-name-aware -- excludes coincidental numeric matches on unrelated fields)")
    print("=" * 70)

    delete_id_set = set(delete_ids)
    for table_name in TABLES_TO_SCAN:
        try:
            items = scan_all(table_name)
        except Exception as exc:
            print(f"\n{table_name}: could not scan ({exc})")
            continue

        hits = []
        for item in items:
            key = item.get("employee_id") or item.get("schedule_id") or item.get("simulation_id") or item.get("scheduling_cycle_id") or item.get("batch_id")
            matches = find_ids_anywhere(item, delete_id_set)
            if matches:
                hits.append((key, matches))

        print(f"\n{table_name}: {len(items)} items scanned, {len(hits)} item(s) reference a deletion-candidate ID")
        for key, matches in hits[:30]:
            unique_paths = sorted({f"{p}={v}" for p, v in matches})
            print(f"  item[{key}]: {unique_paths}")
        if len(hits) > 30:
            print(f"  ... and {len(hits) - 30} more")

    print("\nDone. This script made no changes.")


if __name__ == "__main__":
    main()
