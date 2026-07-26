"""Migrate the refreshed Sunday employee dataset in MIGRATION_DATA_DIR
into DynamoDB Local.

Idempotent -- safe to re-run. Existing Employees/DigitalTwins/ScoringConfig
records and existing per-employee QuestionnaireAnswers sets are never
overwritten; they are reported as skipped. The employee_id sequence is only
ever raised, never lowered.

This is a historical migration, not the onboarding transaction service: each
employee's writes are independent, so one employee's failure does not roll
back employees that already migrated successfully. All structural validation
runs before any DynamoDB write; if it fails, nothing is written.

MIGRATION_DATA_DIR is the only data source. This script never reads from
uploads/ or S3.

Usage:
    cd backend && python scripts/migrate_data.py
"""
import json
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from repositories.digital_twin_repository import DigitalTwinRepository  # noqa: E402
from repositories.employee_repository import EmployeeRepository  # noqa: E402
from repositories.exceptions import ItemAlreadyExistsError  # noqa: E402
from repositories.questionnaire_answers_repository import (  # noqa: E402
    QuestionnaireAnswersRepository,
)
from repositories.scoring_config_repository import ScoringConfigRepository  # noqa: E402
from repositories.sequence_repository import SequenceRepository  # noqa: E402
from services.dynamo_client import get_dynamodb_client  # noqa: E402


class MigrationError(Exception):
    """Raised when pre-migration validation fails. Nothing is written when this is raised."""


REQUIRED_FILES = {
    "employees.csv",
    "employee_digital_twins.csv",
    "questionnaire_answers.csv",
    "questionnaire_catalog.csv",
    "questionnaire_answers_wide.csv",
    "owner_scoring_config.json",
}

REQUIRED_TABLES = ["Employees", "QuestionnaireAnswers", "DigitalTwins", "ScoringConfig", "Sequences"]

REQUIRED_EMPLOYEE_COLUMNS = {
    "employee_id", "full_name", "gender", "age", "role", "branch_id",
    "branch_city", "tenure_months", "calculated_performance_score", "status",
}

CATEGORY_SCORE_COLUMNS = [
    "sales_readiness_score", "customer_service_score", "reliability_score",
    "teamwork_score", "initiative_score", "availability_score",
    "retention_intent_score", "physical_readiness_score",
]

REQUIRED_TWIN_COLUMNS = {
    "employee_id", "overall_twin_score", "profile_confidence", "completed_shifts_total",
    *CATEGORY_SCORE_COLUMNS,
}

REQUIRED_ANSWER_COLUMNS = {"employee_id", "question_id", "answer"}
REQUIRED_CATALOG_COLUMNS = {"question_id", "section", "question", "answer_type"}
REQUIRED_SCORING_CONFIG_KEYS = {
    "categories", "questionnaire_initial_weight", "historical_performance_weight",
    "confidence_rule",
}

EXPECTED_QUESTION_IDS = [f"Q{i:02d}" for i in range(1, 27)]

# Columns in employee_digital_twins.csv that duplicate employees.csv's own
# profile fields. These belong to the Employees record, not DigitalTwins.
TWIN_PROFILE_OVERLAP_COLUMNS = {
    "full_name", "gender", "age", "role", "branch_id", "branch_city",
    "tenure_months", "status",
}

EXPECTED_EMPLOYEE_COUNT = 82
EXPECTED_QUESTIONNAIRE_ANSWER_COUNT = 2132
EXPECTED_CATALOG_QUESTION_COUNT = 26


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _denumpify(value):
    """Convert numpy scalar types (from pandas) to native Python types, and
    pandas' NaN-for-missing sentinel to None. to_dynamo() requires native
    Python types -- numpy.int64 is not a subclass of int and would fail
    DynamoDB serialization silently different from a plain int.
    """
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def _row_to_dict(row):
    return {col: _denumpify(val) for col, val in row.items()}


def get_data_dir():
    data_dir = os.getenv("MIGRATION_DATA_DIR")
    if not data_dir:
        raise MigrationError("MIGRATION_DATA_DIR environment variable is not set")
    path = Path(data_dir)
    if not path.is_dir():
        raise MigrationError(f"MIGRATION_DATA_DIR does not exist or is not a directory: {path}")
    return path


def verify_required_files(data_dir):
    missing = sorted(name for name in REQUIRED_FILES if not (data_dir / name).exists())
    if missing:
        raise MigrationError(f"Missing required migration files in {data_dir}: {missing}")


def verify_required_tables_exist():
    client = get_dynamodb_client()
    existing = set(client.list_tables().get("TableNames", []))
    missing = [t for t in REQUIRED_TABLES if t not in existing]
    if missing:
        raise MigrationError(
            f"Missing required DynamoDB tables: {missing}. Run scripts/create_tables.py first."
        )


def load_source_data(data_dir):
    employees_df = pd.read_csv(data_dir / "employees.csv")
    twins_df = pd.read_csv(data_dir / "employee_digital_twins.csv")
    answers_df = pd.read_csv(data_dir / "questionnaire_answers.csv")
    catalog_df = pd.read_csv(data_dir / "questionnaire_catalog.csv")
    wide_df = pd.read_csv(data_dir / "questionnaire_answers_wide.csv")
    with open(data_dir / "owner_scoring_config.json", encoding="utf-8") as f:
        scoring_config = json.load(f)
    return employees_df, twins_df, answers_df, catalog_df, wide_df, scoring_config


# ---------------------------------------------------------------------------
# Phase A: structural validation. Nothing is written until this passes.
# ---------------------------------------------------------------------------

def validate_wide_matches_long(answers_df, wide_df):
    errors = []

    long_employee_ids = set(answers_df["employee_id"].tolist())
    wide_employee_ids = set(wide_df["employee_id"].tolist())
    if long_employee_ids != wide_employee_ids:
        errors.append(
            "questionnaire_answers.csv and questionnaire_answers_wide.csv cover different "
            f"employees (only in long: {sorted(long_employee_ids - wide_employee_ids)}, "
            f"only in wide: {sorted(wide_employee_ids - long_employee_ids)})"
        )

    pivoted = answers_df.pivot(index="employee_id", columns="question_id", values="answer")
    wide_by_employee = wide_df.set_index("employee_id")

    for employee_id in sorted(long_employee_ids & wide_employee_ids):
        for qid in EXPECTED_QUESTION_IDS:
            long_answer = None
            if employee_id in pivoted.index and qid in pivoted.columns:
                value = pivoted.loc[employee_id, qid]
                long_answer = None if pd.isna(value) else value

            wide_answer = None
            if qid in wide_by_employee.columns:
                value = wide_by_employee.loc[employee_id, qid]
                wide_answer = None if pd.isna(value) else value

            if long_answer != wide_answer:
                errors.append(
                    f"employee {employee_id} question {qid}: long format = {long_answer!r}, "
                    f"wide format = {wide_answer!r}"
                )

    return errors


def validate_structure(employees_df, twins_df, answers_df, catalog_df, wide_df, scoring_config):
    errors = []

    missing = REQUIRED_EMPLOYEE_COLUMNS - set(employees_df.columns)
    if missing:
        errors.append(f"employees.csv missing columns: {sorted(missing)}")

    missing = REQUIRED_TWIN_COLUMNS - set(twins_df.columns)
    if missing:
        errors.append(f"employee_digital_twins.csv missing columns: {sorted(missing)}")

    missing = REQUIRED_ANSWER_COLUMNS - set(answers_df.columns)
    if missing:
        errors.append(f"questionnaire_answers.csv missing columns: {sorted(missing)}")

    missing = REQUIRED_CATALOG_COLUMNS - set(catalog_df.columns)
    if missing:
        errors.append(f"questionnaire_catalog.csv missing columns: {sorted(missing)}")

    missing = ({"employee_id", *EXPECTED_QUESTION_IDS}) - set(wide_df.columns)
    if missing:
        errors.append(f"questionnaire_answers_wide.csv missing columns: {sorted(missing)}")

    missing = REQUIRED_SCORING_CONFIG_KEYS - set(scoring_config.keys())
    if missing:
        errors.append(f"owner_scoring_config.json missing keys: {sorted(missing)}")

    # Stop early if columns/keys are missing -- everything below assumes they exist.
    if errors:
        raise MigrationError("Structural validation failed:\n  - " + "\n  - ".join(errors))

    if not pd.api.types.is_numeric_dtype(employees_df["employee_id"]):
        errors.append("employees.csv employee_id column is not numeric")
    if employees_df["employee_id"].isna().any():
        errors.append("employees.csv contains missing employee_id values")
    duplicate_employee_ids = employees_df["employee_id"][
        employees_df["employee_id"].duplicated()
    ].tolist()
    if duplicate_employee_ids:
        errors.append(f"employees.csv contains duplicate employee_id values: {duplicate_employee_ids}")

    catalog_ids = catalog_df["question_id"].tolist()
    if len(catalog_ids) != EXPECTED_CATALOG_QUESTION_COUNT:
        errors.append(
            f"questionnaire_catalog.csv has {len(catalog_ids)} questions, "
            f"expected {EXPECTED_CATALOG_QUESTION_COUNT}"
        )
    if len(set(catalog_ids)) != len(catalog_ids):
        errors.append("questionnaire_catalog.csv contains duplicate question_id values")
    if sorted(catalog_ids) != EXPECTED_QUESTION_IDS:
        errors.append(
            f"questionnaire_catalog.csv question IDs do not match expected set {EXPECTED_QUESTION_IDS}"
        )

    unknown_question_ids = set(answers_df["question_id"].tolist()) - set(catalog_ids)
    if unknown_question_ids:
        errors.append(
            f"questionnaire_answers.csv references question IDs not in the catalog: "
            f"{sorted(unknown_question_ids)}"
        )

    categories = scoring_config.get("categories", {})
    expected_categories = {c[: -len("_score")] for c in CATEGORY_SCORE_COLUMNS}
    missing_categories = expected_categories - set(categories.keys())
    if missing_categories:
        errors.append(f"owner_scoring_config.json categories missing: {sorted(missing_categories)}")
    else:
        weight_values = list(categories.values())
        if not all(isinstance(w, (int, float)) and math.isfinite(w) for w in weight_values):
            errors.append("owner_scoring_config.json category weights must be finite numbers")
        else:
            total = sum(weight_values)
            if abs(total - 1.0) > 1e-6:
                errors.append(
                    f"owner_scoring_config.json category weights sum to {total}, expected 1.0"
                )

    if len(employees_df) != EXPECTED_EMPLOYEE_COUNT:
        errors.append(f"employees.csv has {len(employees_df)} rows, expected {EXPECTED_EMPLOYEE_COUNT}")
    if len(twins_df) != EXPECTED_EMPLOYEE_COUNT:
        errors.append(
            f"employee_digital_twins.csv has {len(twins_df)} rows, expected {EXPECTED_EMPLOYEE_COUNT}"
        )
    if len(answers_df) != EXPECTED_QUESTIONNAIRE_ANSWER_COUNT:
        errors.append(
            f"questionnaire_answers.csv has {len(answers_df)} rows, "
            f"expected {EXPECTED_QUESTIONNAIRE_ANSWER_COUNT}"
        )

    errors.extend(validate_wide_matches_long(answers_df, wide_df))

    if errors:
        raise MigrationError("Structural validation failed:\n  - " + "\n  - ".join(errors))


# ---------------------------------------------------------------------------
# Phase A continued: per-employee semantic validation. Employees whose
# required employee/twin/questionnaire relationship is incomplete are
# excluded from ALL writes (no partial units), but do not block other
# employees.
# ---------------------------------------------------------------------------

def validate_semantics(employees_df, twins_df, answers_df):
    employee_ids = set(employees_df["employee_id"].tolist())
    twin_ids_list = twins_df["employee_id"].tolist()
    twin_ids = set(twin_ids_list)

    invalid = {}

    def mark(employee_id, reason):
        invalid.setdefault(employee_id, []).append(reason)

    duplicate_twin_ids = twins_df["employee_id"][twins_df["employee_id"].duplicated()].tolist()
    for eid in duplicate_twin_ids:
        mark(eid, "duplicate Digital Twin record")

    for eid in twin_ids - employee_ids:
        mark(eid, "Digital Twin references unknown employee_id")

    for eid in employee_ids - twin_ids:
        mark(eid, "employee has no Digital Twin record")

    answer_employee_ids = set(answers_df["employee_id"].tolist())
    for eid in answer_employee_ids - employee_ids:
        mark(eid, "questionnaire answers reference unknown employee_id")

    for eid, group in answers_df.groupby("employee_id")["question_id"]:
        qids = list(group)
        if len(qids) != len(set(qids)):
            mark(eid, "duplicate employee_id + question_id pairs in questionnaire answers")
        if len(set(qids)) != 26:
            mark(eid, f"employee has {len(set(qids))} unique questionnaire answers, expected 26")

    for eid in employee_ids - answer_employee_ids:
        mark(eid, "employee has no questionnaire answers")

    numeric_cols = [c for c in twins_df.columns if pd.api.types.is_numeric_dtype(twins_df[c])]
    for _, row in twins_df.iterrows():
        eid = row["employee_id"]
        for col in numeric_cols:
            value = row[col]
            if pd.isna(value) or not math.isfinite(float(value)):
                mark(eid, f"Digital Twin field '{col}' is not a finite number")

    valid_ids = sorted(_denumpify(eid) for eid in (employee_ids - set(invalid.keys())))
    invalid = {_denumpify(eid): reasons for eid, reasons in invalid.items()}
    return valid_ids, invalid


# ---------------------------------------------------------------------------
# Phase B: migration writes
# ---------------------------------------------------------------------------

def _new_report():
    return {
        "employees": {"created": 0, "skipped": 0, "invalid": 0, "failed": 0},
        "questionnaire_answers": {"created": 0, "skipped": 0, "invalid": 0, "failed": 0},
        "digital_twins": {"created": 0, "skipped": 0, "invalid": 0, "failed": 0},
        "scoring_config": {"created": 0, "skipped": 0, "invalid": 0, "failed": 0},
        "sequences": {"initialized": 0, "updated": 0, "unchanged": 0, "failed": 0},
    }


def migrate(employees_df, twins_df, answers_df, scoring_config, valid_employee_ids, invalid_employees):
    employee_repo = EmployeeRepository()
    twin_repo = DigitalTwinRepository()
    answers_repo = QuestionnaireAnswersRepository()
    scoring_repo = ScoringConfigRepository()
    sequence_repo = SequenceRepository()

    report = _new_report()
    report["employees"]["invalid"] = len(invalid_employees)
    report["digital_twins"]["invalid"] = len(invalid_employees)

    employees_by_id = {_denumpify(row["employee_id"]): _row_to_dict(row) for _, row in employees_df.iterrows()}
    twins_by_id = {_denumpify(row["employee_id"]): _row_to_dict(row) for _, row in twins_df.iterrows()}

    answers_by_employee = {}
    for eid, group in answers_df.groupby("employee_id"):
        answers_by_employee[_denumpify(eid)] = [_row_to_dict(row) for _, row in group.iterrows()]

    for employee_id in valid_employee_ids:
        employee_row = employees_by_id[employee_id]
        twin_row = twins_by_id[employee_id]
        answer_rows = answers_by_employee[employee_id]

        try:
            employee_repo.create(employee_row)
            report["employees"]["created"] += 1
        except ItemAlreadyExistsError:
            report["employees"]["skipped"] += 1
        except Exception as exc:
            report["employees"]["failed"] += 1
            print(f"  FAILED employee_id {employee_id} (Employees): {exc}")

        twin_item = {k: v for k, v in twin_row.items() if k not in TWIN_PROFILE_OVERLAP_COLUMNS}
        try:
            twin_repo.create(twin_item)
            report["digital_twins"]["created"] += 1
        except ItemAlreadyExistsError:
            report["digital_twins"]["skipped"] += 1
        except Exception as exc:
            report["digital_twins"]["failed"] += 1
            print(f"  FAILED employee_id {employee_id} (DigitalTwins): {exc}")

        answers = [
            {
                "question_id": row["question_id"],
                "answer": row["answer"],
                "answered_at": row.get("generated_at"),
                "data_source": row.get("data_source"),
            }
            for row in answer_rows
        ]
        try:
            answers_repo.put_answers(employee_id, answers)
            report["questionnaire_answers"]["created"] += len(answers)
        except ItemAlreadyExistsError:
            report["questionnaire_answers"]["skipped"] += len(answers)
        except Exception as exc:
            report["questionnaire_answers"]["failed"] += len(answers)
            print(f"  FAILED employee_id {employee_id} (QuestionnaireAnswers): {exc}")

    try:
        scoring_repo.create_initial(dict(scoring_config))
        report["scoring_config"]["created"] += 1
    except ItemAlreadyExistsError:
        report["scoring_config"]["skipped"] += 1
    except Exception as exc:
        report["scoring_config"]["failed"] += 1
        print(f"  FAILED ScoringConfig: {exc}")

    max_employee_id = int(employees_df["employee_id"].max())
    try:
        _, action = sequence_repo.ensure_at_least("employee_id", max_employee_id)
        report["sequences"][action] += 1
    except Exception as exc:
        report["sequences"]["failed"] += 1
        print(f"  FAILED Sequences employee_id: {exc}")

    return report


def print_report(report, invalid_employees):
    print()
    print("=" * 70)
    print("MIGRATION REPORT")
    print("=" * 70)
    for entity, counts in report.items():
        label = entity.replace("_", " ").title()
        parts = ", ".join(f"{k}={v}" for k, v in counts.items())
        print(f"{label}: {parts}")

    if invalid_employees:
        print()
        print(f"Invalid employees excluded from migration ({len(invalid_employees)}):")
        for eid, reasons in sorted(invalid_employees.items()):
            print(f"  - employee_id {eid}: {'; '.join(reasons)}")


def main():
    print("=" * 70)
    print("DIGITAL TWIN DATA MIGRATION")
    print("=" * 70)

    try:
        data_dir = get_data_dir()
        print(f"MIGRATION_DATA_DIR = {data_dir.resolve()}")

        verify_required_files(data_dir)
        print("PASS: all required source files present")

        verify_required_tables_exist()
        print("PASS: all 5 DynamoDB tables present")

        employees_df, twins_df, answers_df, catalog_df, wide_df, scoring_config = load_source_data(data_dir)
        print(
            f"Loaded: {len(employees_df)} employees, {len(twins_df)} digital twins, "
            f"{len(answers_df)} questionnaire answers, {len(catalog_df)} catalog questions"
        )

        validate_structure(employees_df, twins_df, answers_df, catalog_df, wide_df, scoring_config)
        print("PASS: structural validation (files, columns, counts, catalog, weights, wide/long consistency)")
    except MigrationError as exc:
        print()
        print("MIGRATION ABORTED -- validation failed. Nothing was written to DynamoDB.")
        print(str(exc))
        sys.exit(1)

    valid_ids, invalid = validate_semantics(employees_df, twins_df, answers_df)
    print(f"PASS: semantic validation -- {len(valid_ids)} valid employees, {len(invalid)} invalid")

    report = migrate(employees_df, twins_df, answers_df, scoring_config, valid_ids, invalid)
    print_report(report, invalid)

    if any(counts.get("failed", 0) for counts in report.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
