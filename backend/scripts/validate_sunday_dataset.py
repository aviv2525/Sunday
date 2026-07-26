"""Validate the real Sunday dataset (Step 17 Phase 2) and write
backend/output/validation_report.json.

Pulls every required file from S3 under S3_DATA_PREFIX (default "Sunday/")
into SUNDAY_DATA_LOCAL_DIR (default a repository-relative backend/data/sunday/
directory, downloading only what's missing or stale), loads it into
DataFrames, and runs services/sunday_data_validator.py's full check suite.

Exits non-zero on FAIL, so this can gate Phase 3's Digital Twin bootstrap
(per the hard constraint: Digital Twin generation must not run if validation
contains errors).

Usage:
    cd backend && python scripts/validate_sunday_dataset.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import sunday_data_loader  # noqa: E402
from services import sunday_data_validator  # noqa: E402

OUTPUT_PATH = Path(__file__).resolve().parents[1] / "output" / "validation_report.json"


def main():
    print("=" * 70)
    print("SUNDAY DATASET VALIDATION")
    print("=" * 70)
    print(f"S3_DATA_PREFIX = {sunday_data_loader.S3_DATA_PREFIX}")
    print(f"SUNDAY_DATA_LOCAL_DIR = {sunday_data_loader.SUNDAY_DATA_LOCAL_DIR}")

    downloaded = sunday_data_loader.ensure_files_exist_locally(
        sunday_data_loader.REQUIRED_FILES, sunday_data_loader.SUNDAY_DATA_LOCAL_DIR,
    )
    print(f"Ensured {len(downloaded)} file(s) present locally (downloaded from S3 if missing/stale).")

    frames = sunday_data_loader.load_all_frames(sunday_data_loader.SUNDAY_DATA_LOCAL_DIR)
    version = sunday_data_loader.dataset_version(sunday_data_loader.SUNDAY_DATA_LOCAL_DIR)

    report = sunday_data_validator.validate(
        frames, dataset_prefix=sunday_data_loader.S3_DATA_PREFIX, dataset_version_str=version,
    )

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    print(f"\nFiles checked: {report['files_checked']}")
    print(f"Row counts: {report['row_counts']}")
    print(f"\nErrors ({len(report['errors'])}):")
    for e in report["errors"]:
        print(f"  - {e}")
    print(f"\nWarnings ({len(report['warnings'])}):")
    for w in report["warnings"]:
        print(f"  - {w}")
    print(f"\nStatus: {report['status']}")
    print(f"Report written to {OUTPUT_PATH}")

    if report["status"] == "FAIL":
        sys.exit(1)


if __name__ == "__main__":
    main()
