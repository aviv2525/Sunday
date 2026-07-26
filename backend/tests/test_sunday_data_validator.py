"""Tests for services/sunday_data_validator.py -- pure in-memory DataFrame
checks, no S3/DynamoDB/network dependency. Builds a small, fully-valid
synthetic dataset and mutates copies of it to exercise each error/warning
path independently.
"""
import copy

import pandas as pd
import pytest

from services import sunday_data_validator as svc


def _catalog_rows():
    rows = []
    for i in range(1, 31):
        qid = f"Q{i:02d}"
        rows.append({
            "question_id": qid, "section_en": "Background", "section_he": "רקע",
            "question_en": f"Question {i}", "question_he": f"שאלה {i}",
            "answer_type": "single_choice", "dimension": "d", "reverse_scored": "No",
            "status": "New – response collection required" if i >= 27 else "Existing",
        })
    return rows


def _answer_rows(employee_ids):
    rows = []
    for eid in employee_ids:
        for i in range(1, 27):  # only Q01-Q26 answered, matching the real dataset
            rows.append({
                "employee_id": eid, "employee_name": f"Employee {eid}", "question_id": f"Q{i:02d}",
                "answer_en": "Option A", "answer_he": "אפשרות א", "generated_at": "2026-07-17",
                "data_source": "synthetic",
            })
    return rows


@pytest.fixture
def valid_frames():
    return {
        "employees": pd.DataFrame([
            {"employee_id": 1, "full_name": "Alice", "gender": "Female", "age": 30, "role": "employee",
             "branch_id": 1, "branch_city": "Tel Aviv", "tenure_months": 5,
             "calculated_performance_score": 70.0, "status": "active"},
            {"employee_id": 2, "full_name": "Bob", "gender": "Male", "age": 35, "role": "employee",
             "branch_id": 1, "branch_city": "Tel Aviv", "tenure_months": 10,
             "calculated_performance_score": 75.0, "status": "active"},
        ]),
        "branches": pd.DataFrame([
            {"branch_id": 1, "city": "Tel Aviv", "location_name": "Main", "region": "Center",
             "square_meters": 100, "monthly_rent_ils": 1000, "monthly_revenue_ils": 5000,
             "employee_count": 2, "branch_type": "flagship"},
        ]),
        "shifts": pd.DataFrame([
            {"shift_id": "s1", "date": "2026-01-01", "weekday": "Thursday", "shift_type": "Morning",
             "branch_id": 1, "branch_city": "Tel Aviv", "employee_id": 1, "employee_name": "Alice", "hours_worked": 8},
            {"shift_id": "s2", "date": "2026-01-02", "weekday": "Friday", "shift_type": "Evening",
             "branch_id": 1, "branch_city": "Tel Aviv", "employee_id": 2, "employee_name": "Bob", "hours_worked": 8},
        ]),
        "sales": pd.DataFrame([
            {"sale_id": "sa1", "date": "2026-01-01", "weekday": "Thursday", "branch_id": 1, "branch_city": "Tel Aviv",
             "shift_id": "s1", "shift_type": "Morning", "employee_id": 1, "employee_name": "Alice",
             "product_id": "p1", "product_name": "Widget", "category": "General",
             "quantity": 2, "total_sales_ils": 100.0, "total_cost_ils": 50.0, "gross_profit_ils": 50.0},
        ]),
        "shift_requests": pd.DataFrame([
            {"request_id": "r1", "branch_id": 1, "branch_city": "Tel Aviv", "employee_id": 1, "employee_name": "Alice",
             "week_start": "2026-01-01", "available_day": "Thursday", "preferred_shift": "Morning",
             "submitted_at": "2026-01-01"},
        ]),
        "daily_branch_cash": pd.DataFrame([
            {"cash_id": "c1", "branch_id": 1, "branch_city": "Tel Aviv", "date": "2026-01-01",
             "expected_cash_ils": 100.0, "actual_cash_ils": 100.0, "cash_difference_ils": 0.0, "cash_issue": False},
        ]),
        "branch_inventory": pd.DataFrame([
            {"inventory_id": "i1", "branch_id": 1, "branch_city": "Tel Aviv", "product_id": "p1",
             "product_name": "Widget", "stock_units": 10, "reorder_point": 2, "stock_status": "ok"},
        ]),
        "products": pd.DataFrame([
            {"product_id": "p1", "product_name": "Widget", "category": "General",
             "cost_price_ils": 25.0, "sale_price_ils": 50.0},
        ]),
        "questionnaire_catalog_bilingual": pd.DataFrame(_catalog_rows()),
        "questionnaire_answer_options_bilingual": pd.DataFrame([
            {"question_id": "Q01", "answer_code": "Q01_O01", "score_value": None,
             "answer_en": "Option A", "answer_he": "אפשרות א", "source_status": "Observed in current dataset"},
        ]),
        "questionnaire_answers_he": pd.DataFrame(_answer_rows([1, 2])),
        "employee_digital_twins": pd.DataFrame([{"employee_id": 1}, {"employee_id": 2}]),
        "owner_scoring_config": {
            "categories": {"sales_readiness": 1.0}, "questionnaire_initial_weight": 0.35,
            "historical_performance_weight": 0.65, "confidence_rule": "min(0.95, 0.35 + completed_shifts / 120)",
        },
    }


def test_valid_dataset_passes_with_no_errors(valid_frames):
    report = svc.validate(valid_frames, dataset_prefix="Sunday/", dataset_version_str="sha256:abc")
    assert report["errors"] == []
    assert report["status"] == "PASS"
    assert report["dataset_prefix"] == "Sunday/"
    assert report["dataset_version"] == "sha256:abc"
    assert report["row_counts"]["employees"] == 2


def test_q27_to_q30_unanswered_is_a_warning_not_an_error(valid_frames):
    report = svc.validate(valid_frames)
    assert report["status"] == "PASS"
    assert any("Q27" in w for w in report["warnings"])


def test_empty_score_value_is_a_warning_not_an_error(valid_frames):
    report = svc.validate(valid_frames)
    assert report["status"] == "PASS"
    assert any("score_value" in w for w in report["warnings"])


def test_missing_required_file_is_an_error(valid_frames):
    frames = dict(valid_frames)
    del frames["branches"]
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("branches" in e for e in report["errors"])


def test_missing_required_column_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["employees"] = frames["employees"].drop(columns=["status"])
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("missing required columns" in e and "employees" in e for e in report["errors"])


def test_duplicate_employee_id_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["employees"] = pd.concat([frames["employees"], frames["employees"].iloc[[0]]], ignore_index=True)
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("duplicate employee_id" in e for e in report["errors"])


def test_orphan_employee_id_in_shifts_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["shifts"].loc[0, "employee_id"] = 999
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("shifts" in e and "999" in e for e in report["errors"])


def test_previously_deleted_employee_reappearing_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    deleted_id = svc.DELETE_EMPLOYEE_IDS[0]
    frames["employees"].loc[0, "employee_id"] = deleted_id
    frames["shifts"].loc[0, "employee_id"] = deleted_id
    frames["questionnaire_answers_he"].loc[frames["questionnaire_answers_he"]["employee_id"] == 1, "employee_id"] = deleted_id
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any(str(deleted_id) in e and "hard-deleted" in e for e in report["errors"])


def test_invalid_branch_id_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["shifts"].loc[0, "branch_id"] = 999
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("branch_id" in e and "999" in e for e in report["errors"])


def test_unknown_question_id_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["questionnaire_answers_he"].loc[0, "question_id"] = "Q99"
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("Q99" in e for e in report["errors"])


def test_missing_catalog_question_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["questionnaire_catalog_bilingual"] = frames["questionnaire_catalog_bilingual"][
        frames["questionnaire_catalog_bilingual"]["question_id"] != "Q05"
    ]
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("Q05" in e for e in report["errors"])


def test_duplicate_questionnaire_answer_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["questionnaire_answers_he"] = pd.concat(
        [frames["questionnaire_answers_he"], frames["questionnaire_answers_he"].iloc[[0]]], ignore_index=True,
    )
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("duplicate employee_id+question_id" in e for e in report["errors"])


def test_empty_required_field_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["employees"].loc[0, "full_name"] = None
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("full_name" in e for e in report["errors"])


def test_negative_tenure_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["employees"].loc[0, "tenure_months"] = -1
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("tenure_months" in e for e in report["errors"])


def test_implausible_age_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["employees"].loc[0, "age"] = 5
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("age" in e for e in report["errors"])


def test_bad_date_format_is_an_error(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["shifts"].loc[0, "date"] = "01/01/2026"
    report = svc.validate(frames)
    assert report["status"] == "FAIL"
    assert any("YYYY-MM-DD" in e for e in report["errors"])


def test_hebrew_text_with_no_hebrew_characters_is_a_warning(valid_frames):
    frames = copy.deepcopy(valid_frames)
    frames["questionnaire_catalog_bilingual"]["question_he"] = "not hebrew at all"
    report = svc.validate(frames)
    assert any("encoding issue" in w for w in report["warnings"])


def test_valid_dataset_hebrew_columns_produce_no_encoding_warning(valid_frames):
    report = svc.validate(valid_frames)
    assert not any("encoding issue" in w for w in report["warnings"])
