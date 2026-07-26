"""One-time seed of the Branches DynamoDB table from branches.csv.

Idempotent -- safe to re-run. Existing branch_id records are never
overwritten; they are reported as skipped.

Source is backend/uploads/branches.csv (the same local cache the app's
upload flow and business_analysis_tools already use) -- not S3 or
MIGRATION_DATA_DIR, since branches.csv isn't part of that dataset.

Usage:
    cd backend && python scripts/migrate_branches.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from repositories.branch_repository import BranchRepository  # noqa: E402
from repositories.exceptions import ItemAlreadyExistsError  # noqa: E402

BRANCHES_CSV_PATH = Path(__file__).resolve().parents[1] / "uploads" / "branches.csv"

REQUIRED_COLUMNS = {
    "branch_id", "city", "location_name", "region", "square_meters",
    "monthly_rent_ils", "monthly_revenue_ils", "employee_count", "branch_type",
}


def migrate(branches_df, branch_repo=None):
    branch_repo = branch_repo or BranchRepository()

    created, skipped, failed = [], [], []
    for _, row in branches_df.iterrows():
        branch_id = int(row["branch_id"])
        item = {
            "branch_id": branch_id,
            "branch_city": str(row["city"]),
            "location_name": str(row["location_name"]),
            "region": str(row["region"]),
            "square_meters": int(row["square_meters"]),
            "monthly_rent_ils": float(row["monthly_rent_ils"]),
            "monthly_revenue_ils": float(row["monthly_revenue_ils"]),
            "employee_count": int(row["employee_count"]),
            "branch_type": str(row["branch_type"]),
        }
        try:
            branch_repo.create(item)
            created.append(branch_id)
        except ItemAlreadyExistsError:
            skipped.append(branch_id)
        except Exception as exc:  # noqa: BLE001
            failed.append((branch_id, str(exc)))
            print(f"  FAILED branch_id {branch_id}: {exc}")

    return created, skipped, failed


def main():
    if not BRANCHES_CSV_PATH.exists():
        print(f"FAIL: {BRANCHES_CSV_PATH} not found")
        sys.exit(1)

    branches_df = pd.read_csv(BRANCHES_CSV_PATH)
    missing_columns = REQUIRED_COLUMNS - set(branches_df.columns)
    if missing_columns:
        print(f"FAIL: branches.csv is missing required columns: {sorted(missing_columns)}")
        sys.exit(1)

    created, skipped, failed = migrate(branches_df)

    print("Branch migration summary")
    print("=" * 50)
    print(f"Created ({len(created)}): {created}")
    print(f"Skipped, already existed ({len(skipped)}): {skipped}")
    print(f"Failed ({len(failed)}): {[b for b, _ in failed]}")

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
