"""Validation pipeline for the Sunday dataset (Step 17 Phase 2).

Runs entirely over in-memory pandas DataFrames/dicts (see
sunday_data_loader.load_all_frames) -- no S3 or DynamoDB access here, so
this module is fast and fully unit-testable without any network dependency.

Produces one report dict: {dataset_prefix, dataset_version, files_checked,
row_counts, errors, warnings, status, timestamp}. Digital Twin generation
(Phase 3) must refuse to run when status == "FAIL".

Two conditions are ALWAYS warnings, never errors, by explicit design (not an
oversight): Q27-Q30 having zero historical answers (new questions collected
going forward, historical employees legitimately have none yet), and every
row of questionnaire_answer_options_bilingual.csv having an empty
score_value (this dataset generation doesn't carry per-answer scores --
scoring instead reuses the existing config/questionnaire_scoring_rubric.json
rubric, verified this session to score the same Q01-Q26 answer text).
"""
from datetime import datetime, timezone

import pandas as pd

from scripts.cleanup_duplicate_employees import DELETE_EMPLOYEE_IDS

REQUIRED_COLUMNS = {
    "employees": {
        "employee_id", "full_name", "gender", "age", "role", "branch_id",
        "branch_city", "tenure_months", "calculated_performance_score", "status",
    },
    "branches": {
        "branch_id", "city", "location_name", "region", "square_meters",
        "monthly_rent_ils", "monthly_revenue_ils", "employee_count", "branch_type",
    },
    "shifts": {
        "shift_id", "date", "weekday", "shift_type", "branch_id",
        "branch_city", "employee_id", "employee_name", "hours_worked",
    },
    "sales": {
        "sale_id", "date", "weekday", "branch_id", "branch_city", "shift_id",
        "shift_type", "employee_id", "employee_name", "product_id", "product_name",
        "category", "quantity", "total_sales_ils", "total_cost_ils", "gross_profit_ils",
    },
    "shift_requests": {
        "request_id", "branch_id", "branch_city", "employee_id", "employee_name",
        "week_start", "available_day", "preferred_shift", "submitted_at",
    },
    "daily_branch_cash": {
        "cash_id", "branch_id", "branch_city", "date",
        "expected_cash_ils", "actual_cash_ils", "cash_difference_ils", "cash_issue",
    },
    "branch_inventory": {
        "inventory_id", "branch_id", "branch_city", "product_id",
        "product_name", "stock_units", "reorder_point", "stock_status",
    },
    "products": {"product_id", "product_name", "category", "cost_price_ils", "sale_price_ils"},
    "questionnaire_catalog_bilingual": {
        "question_id", "section_en", "section_he", "question_en", "question_he",
        "answer_type", "dimension", "reverse_scored", "status",
    },
    "questionnaire_answer_options_bilingual": {
        "question_id", "answer_code", "score_value", "answer_en", "answer_he", "source_status",
    },
    "questionnaire_answers_he": {
        "employee_id", "employee_name", "question_id", "answer_en",
        "answer_he", "generated_at", "data_source",
    },
    "employee_digital_twins": {"employee_id"},
    "owner_scoring_config": None,  # dict, not a DataFrame -- checked separately
}

REQUIRED_FILE_KEYS = list(REQUIRED_COLUMNS.keys())

EXPECTED_QUESTION_IDS = [f"Q{i:02d}" for i in range(1, 31)]
LATER_QUESTION_IDS = {"Q27", "Q28", "Q29", "Q30"}

DATE_COLUMNS_BY_FRAME = {
    "shifts": ["date"],
    "sales": ["date"],
    "daily_branch_cash": ["date"],
}

REQUIRED_NON_EMPTY_BY_FRAME = {
    "employees": ["employee_id", "full_name", "branch_id", "status"],
    "shifts": ["shift_id", "employee_id", "branch_id", "date"],
    "sales": ["sale_id", "employee_id", "branch_id"],
    "shift_requests": ["request_id", "employee_id", "branch_id"],
    "questionnaire_answers_he": ["employee_id", "question_id"],
}

HEBREW_TEXT_COLUMNS_BY_FRAME = {
    "questionnaire_catalog_bilingual": ["section_he", "question_he"],
    "questionnaire_answer_options_bilingual": ["answer_he"],
    "questionnaire_answers_he": ["answer_he"],
}


def _add_error(errors, message):
    errors.append(message)


def _add_warning(warnings, message):
    warnings.append(message)


def _check_files_and_columns(frames, errors, warnings):
    for key in REQUIRED_FILE_KEYS:
        if key not in frames:
            _add_error(errors, f"Required file missing or unreadable: {key}")
            continue
        expected = REQUIRED_COLUMNS[key]
        if expected is None:
            continue
        frame = frames[key]
        missing = expected - set(frame.columns)
        if missing:
            _add_error(errors, f"{key}: missing required columns {sorted(missing)}")


def _check_owner_scoring_config(frames, errors):
    config = frames.get("owner_scoring_config")
    if config is None:
        return
    required_keys = {"categories", "questionnaire_initial_weight", "historical_performance_weight", "confidence_rule"}
    missing = required_keys - set(config.keys())
    if missing:
        _add_error(errors, f"owner_scoring_config.json missing keys: {sorted(missing)}")


def _check_employee_id_uniqueness(frames, errors):
    employees = frames.get("employees")
    if employees is None:
        return
    duplicated = employees["employee_id"][employees["employee_id"].duplicated()].tolist()
    if duplicated:
        _add_error(errors, f"employees.csv contains duplicate employee_id values: {sorted(set(duplicated))}")


def _check_foreign_employee_ids(frames, errors):
    employees = frames.get("employees")
    if employees is None:
        return
    valid_ids = set(employees["employee_id"].tolist())

    for key in ("shifts", "sales", "questionnaire_answers_he", "shift_requests"):
        frame = frames.get(key)
        if frame is None or "employee_id" not in frame.columns:
            continue
        orphans = sorted(set(frame["employee_id"].tolist()) - valid_ids)
        if orphans:
            _add_error(errors, f"{key}: employee_id values not found in employees.csv: {orphans}")


def _check_deleted_employees_do_not_reappear(frames, errors):
    employees = frames.get("employees")
    if employees is None:
        return
    reappeared = sorted(set(employees["employee_id"].tolist()) & set(DELETE_EMPLOYEE_IDS))
    if reappeared:
        _add_error(
            errors,
            f"employees.csv contains employee_id values previously hard-deleted "
            f"(scripts/cleanup_duplicate_employees.py DELETE_EMPLOYEE_IDS): {reappeared}",
        )


def _check_branch_ids(frames, errors):
    branches = frames.get("branches")
    if branches is None:
        return
    valid_branch_ids = set(branches["branch_id"].tolist())

    for key in ("employees", "shifts", "sales", "shift_requests", "daily_branch_cash", "branch_inventory"):
        frame = frames.get(key)
        if frame is None or "branch_id" not in frame.columns:
            continue
        invalid = sorted(set(frame["branch_id"].tolist()) - valid_branch_ids)
        if invalid:
            _add_error(errors, f"{key}: branch_id values not found in branches.csv: {invalid}")


def _check_question_ids(frames, errors, warnings):
    catalog = frames.get("questionnaire_catalog_bilingual")
    if catalog is None:
        return
    catalog_ids = set(catalog["question_id"].tolist())

    missing_from_catalog = sorted(set(EXPECTED_QUESTION_IDS) - catalog_ids)
    if missing_from_catalog:
        _add_error(errors, f"questionnaire_catalog_bilingual.csv is missing expected question IDs: {missing_from_catalog}")

    unexpected = sorted(catalog_ids - set(EXPECTED_QUESTION_IDS))
    if unexpected:
        _add_warning(warnings, f"questionnaire_catalog_bilingual.csv has question IDs beyond Q01-Q30: {unexpected}")

    for key in ("questionnaire_answers_he", "questionnaire_answer_options_bilingual"):
        frame = frames.get(key)
        if frame is None or "question_id" not in frame.columns:
            continue
        unknown = sorted(set(frame["question_id"].tolist()) - catalog_ids)
        if unknown:
            _add_error(errors, f"{key}: question_id values not found in the catalog: {unknown}")

    answers = frames.get("questionnaire_answers_he")
    if answers is not None:
        answered_ids = set(answers["question_id"].tolist())
        unanswered_later_questions = sorted(LATER_QUESTION_IDS - answered_ids)
        if unanswered_later_questions:
            _add_warning(
                warnings,
                f"No historical answers exist yet for {unanswered_later_questions} -- expected for "
                f"historical employees (these questions are collected going forward), not a data error.",
            )


def _check_duplicate_questionnaire_answers(frames, errors):
    answers = frames.get("questionnaire_answers_he")
    if answers is None:
        return
    pair_counts = answers.groupby(["employee_id", "question_id"]).size()
    duplicated_pairs = pair_counts[pair_counts > 1]
    if len(duplicated_pairs) > 0:
        examples = [f"employee {eid} question {qid} ({count}x)" for (eid, qid), count in duplicated_pairs.items()]
        _add_error(errors, f"questionnaire_answers_he.csv has duplicate employee_id+question_id pairs: {examples}")


def _check_required_fields_not_empty(frames, errors):
    for key, columns in REQUIRED_NON_EMPTY_BY_FRAME.items():
        frame = frames.get(key)
        if frame is None:
            continue
        for column in columns:
            if column not in frame.columns:
                continue
            empty_count = frame[column].isna().sum()
            if empty_count:
                _add_error(errors, f"{key}: column '{column}' has {empty_count} empty/missing value(s)")


def _check_numeric_ranges(frames, errors):
    employees = frames.get("employees")
    if employees is not None:
        if (employees["tenure_months"] < 0).any():
            _add_error(errors, "employees.csv: tenure_months has negative value(s)")
        if ((employees["age"] < 16) | (employees["age"] > 100)).any():
            _add_error(errors, "employees.csv: age has value(s) outside the plausible 16-100 range")

    shifts = frames.get("shifts")
    if shifts is not None and (shifts["hours_worked"] <= 0).any():
        _add_error(errors, "shifts.csv: hours_worked has non-positive value(s)")

    sales = frames.get("sales")
    if sales is not None:
        if (sales["quantity"] < 0).any():
            _add_error(errors, "sales.csv: quantity has negative value(s)")
        if (sales["total_sales_ils"] < 0).any():
            _add_error(errors, "sales.csv: total_sales_ils has negative value(s)")


def _check_date_formats(frames, errors):
    for key, columns in DATE_COLUMNS_BY_FRAME.items():
        frame = frames.get(key)
        if frame is None:
            continue
        for column in columns:
            if column not in frame.columns:
                continue
            parsed = pd.to_datetime(frame[column], format="%Y-%m-%d", errors="coerce")
            bad_count = parsed.isna().sum() - frame[column].isna().sum()
            if bad_count > 0:
                _add_error(errors, f"{key}: column '{column}' has {bad_count} value(s) not in YYYY-MM-DD format")


def _check_hebrew_text_loaded(frames, warnings):
    """Confirms Hebrew columns decoded to real, non-empty text (not mojibake
    or all-blank) -- a real UTF-8 sanity check, not just "the file opened".
    """
    for key, columns in HEBREW_TEXT_COLUMNS_BY_FRAME.items():
        frame = frames.get(key)
        if frame is None:
            continue
        for column in columns:
            if column not in frame.columns:
                continue
            non_empty = frame[column].dropna().astype(str).str.strip()
            non_empty = non_empty[non_empty != ""]
            if len(non_empty) == 0:
                _add_warning(warnings, f"{key}: Hebrew column '{column}' is empty for every row")
                continue
            has_hebrew_char = non_empty.str.contains(r"[֐-׿]", regex=True).any()
            if not has_hebrew_char:
                _add_warning(warnings, f"{key}: Hebrew column '{column}' has no recognizable Hebrew characters -- possible encoding issue")


def _check_score_value_column(frames, warnings):
    """score_value is null for every Q01-Q26 option (verified against the
    real dataset: null for all of Q01-Q26, populated for Q27-Q30) -- Q01-Q26
    is exactly the range the existing questionnaire_scoring_rubric.json
    rubric already scores from answer text, so this is expected and
    documented, never a validation failure. Checking the whole column
    (rather than just Q01-Q26) would be misleading, since Q27-Q30 genuinely
    do carry real score_value data.
    """
    options = frames.get("questionnaire_answer_options_bilingual")
    if options is None or "score_value" not in options.columns or "question_id" not in options.columns:
        return
    rubric_scored_ids = set(EXPECTED_QUESTION_IDS) - LATER_QUESTION_IDS
    rubric_rows = options[options["question_id"].isin(rubric_scored_ids)]
    if len(rubric_rows) > 0 and rubric_rows["score_value"].isna().all():
        _add_warning(
            warnings,
            f"questionnaire_answer_options_bilingual.csv: score_value is empty for every Q01-Q26 option "
            f"row -- expected for this dataset generation; scoring uses the existing "
            f"config/questionnaire_scoring_rubric.json rubric instead (verified compatible with this "
            f"dataset's Q01-Q26 answer text), not a data error.",
        )


def _row_counts(frames):
    counts = {}
    for key, frame in frames.items():
        if isinstance(frame, pd.DataFrame):
            counts[key] = len(frame)
    return counts


def validate(frames, dataset_prefix=None, dataset_version_str=None):
    errors = []
    warnings = []

    _check_files_and_columns(frames, errors, warnings)
    _check_owner_scoring_config(frames, errors)

    # Every check below assumes the DataFrames it touches actually loaded --
    # each check independently no-ops on a missing frame, so a partial
    # dataset still reports every error it can, not just the first one.
    _check_employee_id_uniqueness(frames, errors)
    _check_foreign_employee_ids(frames, errors)
    _check_deleted_employees_do_not_reappear(frames, errors)
    _check_branch_ids(frames, errors)
    _check_question_ids(frames, errors, warnings)
    _check_duplicate_questionnaire_answers(frames, errors)
    _check_required_fields_not_empty(frames, errors)
    _check_numeric_ranges(frames, errors)
    _check_date_formats(frames, errors)
    _check_hebrew_text_loaded(frames, warnings)
    _check_score_value_column(frames, warnings)

    return {
        "dataset_prefix": dataset_prefix,
        "dataset_version": dataset_version_str,
        "files_checked": sorted(frames.keys()),
        "row_counts": _row_counts(frames),
        "errors": errors,
        "warnings": warnings,
        "status": "FAIL" if errors else "PASS",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
