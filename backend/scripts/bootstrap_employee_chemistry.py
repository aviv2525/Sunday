"""One-time bootstrap of the EmployeeChemistry table from the historical
Sunday dataset (synced from S3 -- see services/sunday_data_loader.py).

Run ONCE. After this, EmployeeChemistry is the runtime source of truth;
the Planning Engine reads it directly (services/virtual_shift_service.py's
_chemistry_percentile_lookup) and every completed week updates it
incrementally (services/weekly_performance_service.py), never re-reading
the full historical dataset again.

Usage:
    cd backend && python scripts/bootstrap_employee_chemistry.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.employee_chemistry_service import bootstrap_from_historical  # noqa: E402


def main():
    result = bootstrap_from_historical()

    print("Employee Chemistry bootstrap summary")
    print("=" * 50)
    print(f"Created: {result['created']}")
    print(f"Updated (already present, refreshed): {result['updated']}")


if __name__ == "__main__":
    main()
