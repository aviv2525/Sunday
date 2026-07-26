"""Tests for ml.dataset_builder, against isolated Test*-prefixed DynamoDB
tables (see tests/conftest.py) and small synthetic CSVs written to
pytest's tmp_path -- no reliance on the real "New Data" archive, so these
tests are fast, deterministic, and independent of that external folder.
"""
import pandas as pd
import pytest

from ml.dataset_builder import build_dataset, file_sha256, source_file_hashes

BRANCH_ID = 1
BRANCH_CITY = "Tel Aviv"


def _write_csvs(tmp_path, shifts_rows, sales_rows, cash_rows):
    pd.DataFrame(shifts_rows).to_csv(tmp_path / "shifts.csv", index=False)
    pd.DataFrame(sales_rows).to_csv(tmp_path / "sales.csv", index=False)
    pd.DataFrame(cash_rows).to_csv(tmp_path / "daily_branch_cash.csv", index=False)


def _shift_row(shift_id, date, employee_id, hours_worked=8, weekday="Monday", shift_type="Morning"):
    return {
        "shift_id": shift_id, "date": date, "weekday": weekday, "shift_type": shift_type,
        "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY, "employee_id": employee_id,
        "employee_name": f"Employee {employee_id}", "hours_worked": hours_worked,
    }


def _sale_row(sale_id, shift_id, date, employee_id, total_sales_ils, gross_profit_ils, weekday="Monday", shift_type="Morning"):
    return {
        "sale_id": sale_id, "date": date, "weekday": weekday, "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY,
        "shift_id": shift_id, "shift_type": shift_type, "employee_id": employee_id, "employee_name": f"Employee {employee_id}",
        "product_id": 1, "product_name": "Widget", "category": "General", "quantity": 1,
        "total_sales_ils": total_sales_ils, "total_cost_ils": total_sales_ils - gross_profit_ils, "gross_profit_ils": gross_profit_ils,
    }


def _cash_row(cash_id, date, cash_issue=False):
    return {
        "cash_id": cash_id, "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY, "date": date,
        "expected_cash_ils": 1000, "actual_cash_ils": 1000, "cash_difference_ils": 0, "cash_issue": cash_issue,
    }


def _seed_employee(employee_repo, digital_twin_repo, employee_id, role="employee", tenure=12):
    employee_repo.create({
        "employee_id": employee_id, "full_name": f"Employee {employee_id}", "gender": "Female", "age": 28,
        "role": role, "branch_id": BRANCH_ID, "branch_city": BRANCH_CITY, "tenure_months": tenure, "status": "active",
    })
    digital_twin_repo.create({
        "employee_id": employee_id,
        "sales_readiness_score": 70.0, "customer_service_score": 70.0, "reliability_score": 70.0,
        "teamwork_score": 70.0, "initiative_score": 70.0, "availability_score": 70.0,
        "retention_intent_score": 70.0, "physical_readiness_score": 70.0,
        "overall_twin_score": 70.0, "profile_confidence": 0.8, "completed_shifts_total": 0, "twin_version": 1,
    })


@pytest.fixture
def scoring_config_seeded(scoring_config_repo):
    scoring_config_repo.create_initial({
        "categories": {
            "sales_readiness": 0.25, "customer_service": 0.15, "reliability": 0.15, "teamwork": 0.10,
            "initiative": 0.10, "availability": 0.10, "retention_intent": 0.05, "physical_readiness": 0.10,
        },
        "version": "1.0",
    })
    return scoring_config_repo


def test_builds_one_row_per_shift(tmp_path, employee_repo, digital_twin_repo, scoring_config_seeded):
    _seed_employee(employee_repo, digital_twin_repo, 9501)
    _seed_employee(employee_repo, digital_twin_repo, 9502)

    shifts_rows = [_shift_row(1, "2026-01-05", 9501), _shift_row(1, "2026-01-05", 9502), _shift_row(2, "2026-01-06", 9501)]
    sales_rows = [
        _sale_row(1, 1, "2026-01-05", 9501, 500, 300), _sale_row(2, 1, "2026-01-05", 9502, 400, 240),
        _sale_row(3, 2, "2026-01-06", 9501, 600, 360),
    ]
    cash_rows = [_cash_row(1, "2026-01-05"), _cash_row(2, "2026-01-06")]
    _write_csvs(tmp_path, shifts_rows, sales_rows, cash_rows)

    dataset, report = build_dataset(
        data_dir=tmp_path, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
        scoring_config_repo=scoring_config_seeded,
    )

    assert len(dataset) == 2  # 2 distinct shift_ids -> 2 rows, not 3 (one per employee-shift)
    shift1 = dataset[dataset["shift_id"] == 1].iloc[0]
    assert shift1["staffing_level"] == 2
    assert shift1["actual_sales_ils"] == 900.0  # 500 + 400
    assert shift1["actual_gross_profit_ils"] == 540.0
    assert set(shift1["assigned_employee_ids"].split(",")) == {"9501", "9502"}


def test_prevents_future_data_leakage(tmp_path, employee_repo, digital_twin_repo, scoring_config_seeded):
    """The core leakage-prevention guarantee: an employee's trailing
    features for a shift must reflect ONLY their earlier shifts, never
    that shift itself or any later one.
    """
    _seed_employee(employee_repo, digital_twin_repo, 9501)

    # day1: 100 ILS/hr, day2: 300 ILS/hr, day3: 999 ILS/hr (outlier -- if
    # leakage occurred, it would visibly contaminate an earlier row's
    # trailing average with this distinctive value).
    shifts_rows = [
        _shift_row(1, "2026-01-05", 9501, hours_worked=8),
        _shift_row(2, "2026-01-06", 9501, hours_worked=8),
        _shift_row(3, "2026-01-07", 9501, hours_worked=8),
    ]
    sales_rows = [
        _sale_row(1, 1, "2026-01-05", 9501, 800, 480),   # 100/hr
        _sale_row(2, 2, "2026-01-06", 9501, 2400, 1440),  # 300/hr
        _sale_row(3, 3, "2026-01-07", 9501, 7992, 4800),  # 999/hr
    ]
    cash_rows = [_cash_row(1, "2026-01-05"), _cash_row(2, "2026-01-06"), _cash_row(3, "2026-01-07")]
    _write_csvs(tmp_path, shifts_rows, sales_rows, cash_rows)

    dataset, _ = build_dataset(
        data_dir=tmp_path, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
        scoring_config_repo=scoring_config_seeded,
    )
    dataset = dataset.set_index("shift_id")

    # day1 row: no trailing history at all.
    assert dataset.loc[1, "n_employees_insufficient_history"] == 1
    assert dataset.loc[1, "team_avg_trailing_sales_per_hour"] == 0.0

    # day2 row: trailing = [day1] only (100/hr) -- must NOT be influenced
    # by day2's own 300/hr or day3's future 999/hr.
    assert dataset.loc[2, "team_avg_trailing_sales_per_hour"] == 100.0

    # day3 row: trailing = [day1, day2] = mean(100, 300) = 200 -- must NOT
    # include day3's own 999/hr (which would pull the mean toward ~466).
    assert dataset.loc[3, "team_avg_trailing_sales_per_hour"] == 200.0

    # And the ACTUAL label for day3 correctly reflects its own real outcome.
    assert dataset.loc[3, "actual_sales_per_hour"] == 999.0


def test_same_calendar_day_shifts_never_count_as_trailing_for_each_other(tmp_path, employee_repo, digital_twin_repo, scoring_config_seeded):
    """Cutoff granularity is date-level (see module docstring) -- a
    Morning and Evening shift on the SAME date must never be used as
    trailing history for each other, since intra-day ordering isn't
    recorded in the source data.
    """
    _seed_employee(employee_repo, digital_twin_repo, 9501)

    shifts_rows = [
        _shift_row(1, "2026-01-05", 9501, shift_type="Morning"),
        _shift_row(2, "2026-01-05", 9501, shift_type="Evening"),
    ]
    sales_rows = [_sale_row(1, 1, "2026-01-05", 9501, 800, 480), _sale_row(2, 2, "2026-01-05", 9501, 5000, 3000)]
    cash_rows = [_cash_row(1, "2026-01-05")]
    _write_csvs(tmp_path, shifts_rows, sales_rows, cash_rows)

    dataset, _ = build_dataset(
        data_dir=tmp_path, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
        scoring_config_repo=scoring_config_seeded,
    )
    dataset = dataset.set_index("shift_id")

    # Neither same-day shift has any trailing history from the other.
    assert dataset.loc[1, "n_employees_insufficient_history"] == 1
    assert dataset.loc[2, "n_employees_insufficient_history"] == 1


def test_missing_employee_metadata_dropped_and_reported(tmp_path, employee_repo, digital_twin_repo, scoring_config_seeded):
    _seed_employee(employee_repo, digital_twin_repo, 9501)
    # 9999 is never registered in Employees -- simulates a data-integrity
    # anomaly (should not occur post duplicate-employee-cleanup, but
    # defensively handled, not silently ignored).
    shifts_rows = [_shift_row(1, "2026-01-05", 9501), _shift_row(2, "2026-01-06", 9999)]
    sales_rows = [_sale_row(1, 1, "2026-01-05", 9501, 800, 480), _sale_row(2, 2, "2026-01-06", 9999, 500, 300)]
    cash_rows = [_cash_row(1, "2026-01-05"), _cash_row(2, "2026-01-06")]
    _write_csvs(tmp_path, shifts_rows, sales_rows, cash_rows)

    dataset, report = build_dataset(
        data_dir=tmp_path, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
        scoring_config_repo=scoring_config_seeded,
    )

    assert len(dataset) == 1
    assert report["dropped_missing_employee_metadata"] == 1


def test_no_sales_data_dropped_and_reported(tmp_path, employee_repo, digital_twin_repo, scoring_config_seeded):
    _seed_employee(employee_repo, digital_twin_repo, 9501)
    shifts_rows = [_shift_row(1, "2026-01-05", 9501), _shift_row(2, "2026-01-06", 9501)]
    sales_rows = [_sale_row(1, 1, "2026-01-05", 9501, 800, 480)]  # shift 2 has no matching sales rows at all
    cash_rows = [_cash_row(1, "2026-01-05"), _cash_row(2, "2026-01-06")]
    _write_csvs(tmp_path, shifts_rows, sales_rows, cash_rows)

    dataset, report = build_dataset(
        data_dir=tmp_path, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
        scoring_config_repo=scoring_config_seeded,
    )

    assert len(dataset) == 1
    assert report["dropped_no_sales_data"] == 1


def test_deterministic_repeatability(tmp_path, employee_repo, digital_twin_repo, scoring_config_seeded):
    _seed_employee(employee_repo, digital_twin_repo, 9501)
    _seed_employee(employee_repo, digital_twin_repo, 9502)
    shifts_rows = [_shift_row(1, "2026-01-05", 9501), _shift_row(1, "2026-01-05", 9502), _shift_row(2, "2026-01-06", 9501)]
    sales_rows = [
        _sale_row(1, 1, "2026-01-05", 9501, 500, 300), _sale_row(2, 1, "2026-01-05", 9502, 400, 240),
        _sale_row(3, 2, "2026-01-06", 9501, 600, 360),
    ]
    cash_rows = [_cash_row(1, "2026-01-05"), _cash_row(2, "2026-01-06")]
    _write_csvs(tmp_path, shifts_rows, sales_rows, cash_rows)

    first, _ = build_dataset(data_dir=tmp_path, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, scoring_config_repo=scoring_config_seeded)
    second, _ = build_dataset(data_dir=tmp_path, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, scoring_config_repo=scoring_config_seeded)

    pd.testing.assert_frame_equal(first, second)


def test_source_file_hashes_reproducible_and_sensitive_to_content(tmp_path, employee_repo, digital_twin_repo, scoring_config_seeded):
    _seed_employee(employee_repo, digital_twin_repo, 9501)
    shifts_rows = [_shift_row(1, "2026-01-05", 9501)]
    sales_rows = [_sale_row(1, 1, "2026-01-05", 9501, 500, 300)]
    cash_rows = [_cash_row(1, "2026-01-05")]
    _write_csvs(tmp_path, shifts_rows, sales_rows, cash_rows)

    hashes_first = source_file_hashes(tmp_path)
    hashes_second = source_file_hashes(tmp_path)
    assert hashes_first == hashes_second
    assert set(hashes_first.keys()) == {"shifts.csv", "sales.csv", "daily_branch_cash.csv"}

    # Changing content changes the hash.
    original_hash = file_sha256(tmp_path / "shifts.csv")
    pd.DataFrame([_shift_row(1, "2026-01-05", 9501), _shift_row(2, "2026-01-07", 9501)]).to_csv(tmp_path / "shifts.csv", index=False)
    assert file_sha256(tmp_path / "shifts.csv") != original_hash
