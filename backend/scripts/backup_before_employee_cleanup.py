"""Creates a full, timestamped backup of every table/file the duplicate-
employee cleanup could touch, BEFORE any deletion happens. Read-only with
respect to the source data -- only writes new backup files.

Usage:
    cd backend && python scripts/backup_before_employee_cleanup.py
"""
import json
import shutil
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.dynamo_client import get_dynamodb_resource  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]

DYNAMO_TABLES = [
    "Employees", "QuestionnaireAnswers", "DigitalTwins", "ScoringConfig", "Sequences",
    "ShiftPerformance", "ImportBatches", "WeeklyShiftSubmissions", "ShiftSubmissionBatches",
    "WeeklySchedulingCycles", "WeeklyScheduleRecommendations", "ShiftSimulations",
]

CSV_SOURCES = {
    "data": REPO_ROOT / "data",
    "backend_uploads": BACKEND_ROOT / "uploads",
}


def _json_default(obj):
    if isinstance(obj, Decimal):
        return float(obj) if obj % 1 else int(obj)
    raise TypeError(f"Not JSON serializable: {obj!r}")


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
    return items


def main():
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_dir = BACKEND_ROOT / "backups" / f"duplicate_employee_cleanup_{timestamp}"
    (backup_dir / "dynamodb").mkdir(parents=True, exist_ok=True)

    print(f"Backing up to: {backup_dir}")

    manifest = {"created_at": datetime.now(timezone.utc).isoformat(), "dynamodb_tables": {}, "csv_dirs": {}}

    for table_name in DYNAMO_TABLES:
        try:
            items = scan_all(table_name)
        except Exception as exc:
            print(f"  {table_name}: SKIPPED ({exc})")
            continue
        out_path = backup_dir / "dynamodb" / f"{table_name}.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2, default=_json_default, ensure_ascii=True)
        manifest["dynamodb_tables"][table_name] = len(items)
        print(f"  {table_name}: {len(items)} items -> {out_path.name}")

    for label, src_dir in CSV_SOURCES.items():
        if not src_dir.exists():
            print(f"  {label}: SKIPPED (directory does not exist: {src_dir})")
            continue
        dest_dir = backup_dir / "csv" / label
        shutil.copytree(src_dir, dest_dir)
        copied = [p.name for p in dest_dir.glob("*") if p.is_file()]
        manifest["csv_dirs"][label] = copied
        print(f"  {label}: {len(copied)} file(s) -> csv/{label}/")

    with open(backup_dir / "manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=True)

    print(f"\nBackup complete: {backup_dir}")
    return backup_dir


if __name__ == "__main__":
    main()
