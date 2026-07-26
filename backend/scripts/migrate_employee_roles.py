"""One-time migration of the live Employees table's `role` field from the
legacy 6-value taxonomy (Branch Manager, Shift Manager, Senior Sales
Associate, Sales Associate, Cashier, Visual Merchandiser) to the System
Design Document's 2-value taxonomy (shift_manager, employee).

Source of truth per employee_id: the new employees.csv (already copied to
backend/uploads/employees.csv) if that employee_id is present there.
Employees not covered by the CSV (e.g. onboarded via the API after the
original historical migration) fall back to a mapping rule applied to
their CURRENT role: "Shift Manager"/"Branch Manager" -> shift_manager,
everything else -> employee.

Idempotent -- safe to re-run (updating a role to its already-current value
is a no-op).

Usage:
    cd backend && python scripts/migrate_employee_roles.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from repositories.employee_repository import EmployeeRepository  # noqa: E402

EMPLOYEES_CSV_PATH = Path(__file__).resolve().parents[1] / "uploads" / "employees.csv"

FALLBACK_SHIFT_MANAGER_ROLES = {"Shift Manager", "Branch Manager"}


def _fallback_role(current_role):
    return "shift_manager" if current_role in FALLBACK_SHIFT_MANAGER_ROLES else "employee"


def migrate(csv_role_by_id, employee_repo=None):
    employee_repo = employee_repo or EmployeeRepository()

    updated, skipped, failed = [], [], []
    for employee in employee_repo.list_all():
        employee_id = employee["employee_id"]
        current_role = employee.get("role")

        new_role = csv_role_by_id.get(employee_id)
        if new_role is None:
            new_role = _fallback_role(current_role)

        if current_role == new_role:
            skipped.append(employee_id)
            continue

        try:
            employee_repo.update(employee_id, {"role": new_role})
            updated.append((employee_id, current_role, new_role))
        except Exception as exc:  # noqa: BLE001
            failed.append((employee_id, str(exc)))
            print(f"  FAILED employee_id {employee_id}: {exc}")

    return updated, skipped, failed


def main():
    if not EMPLOYEES_CSV_PATH.exists():
        print(f"FAIL: {EMPLOYEES_CSV_PATH} not found")
        sys.exit(1)

    employees_df = pd.read_csv(EMPLOYEES_CSV_PATH)
    csv_role_by_id = dict(zip(employees_df["employee_id"], employees_df["role"]))

    updated, skipped, failed = migrate(csv_role_by_id)

    print("Employee role migration summary")
    print("=" * 50)
    print(f"Updated ({len(updated)}):")
    for employee_id, old_role, new_role in updated:
        print(f"  employee_id {employee_id}: {old_role!r} -> {new_role!r}")
    print(f"Already correct, skipped ({len(skipped)}): {skipped}")
    print(f"Failed ({len(failed)}): {[eid for eid, _ in failed]}")

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
