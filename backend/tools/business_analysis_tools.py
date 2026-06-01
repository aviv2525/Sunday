from itertools import combinations
from pathlib import Path
import pandas as pd

from services.s3_data_loader import ensure_file_exists_locally


DATA_DIR = Path("uploads")


def load_csv(filename: str, data_dir=DATA_DIR):
    file_path = ensure_file_exists_locally(
        filename=filename,
        local_dir=data_dir,
        s3_prefix="raw"
    )

    return pd.read_csv(file_path)


def load_data(data_dir=DATA_DIR):
    employees = load_csv("employees.csv", data_dir)
    branches = load_csv("branches.csv", data_dir)
    shifts = load_csv("shifts.csv", data_dir)
    sales = load_csv("sales.csv", data_dir)
    cash = load_csv("daily_branch_cash.csv", data_dir)
    shift_requests = load_csv("shift_requests.csv", data_dir)

    return employees, branches, shifts, sales, cash, shift_requests


def calculate_employee_performance(data_dir=DATA_DIR):
    employees, branches, shifts, sales, cash, shift_requests = load_data(
        data_dir)

    employee_sales = (
        sales.groupby(["employee_id", "employee_name"])
        .agg(
            total_sales=("total_sales_ils", "sum"),
            total_profit=("gross_profit_ils", "sum"),
            transactions=("sale_id", "count"),
        )
        .reset_index()
    )

    employee_shifts = (
        shifts.groupby("employee_id")
        .agg(
            shifts_worked=("shift_id", "nunique"),
            total_hours=("hours_worked", "sum"),
        )
        .reset_index()
    )

    df = (
        employees
        .merge(employee_sales, on="employee_id", how="left")
        .merge(employee_shifts, on="employee_id", how="left")
    )

    numeric_cols = [
        "total_sales",
        "total_profit",
        "transactions",
        "shifts_worked",
        "total_hours",
    ]

    df[numeric_cols] = df[numeric_cols].fillna(0)

    df["sales_per_shift"] = df["total_sales"] / \
        df["shifts_worked"].replace(0, 1)
    df["profit_per_shift"] = df["total_profit"] / \
        df["shifts_worked"].replace(0, 1)
    df["sales_per_hour"] = df["total_sales"] / df["total_hours"].replace(0, 1)

    df["calculated_performance_score"] = (
        df["sales_per_shift"].rank(pct=True) * 40
        + df["profit_per_shift"].rank(pct=True) * 30
        + df["sales_per_hour"].rank(pct=True) * 20
        + df["tenure_months"].rank(pct=True) * 10
    ).round(2)

    return df


def get_promotion_candidates(data_dir=DATA_DIR, top_n=5):
    df = calculate_employee_performance(data_dir)

    candidates = df[
        (df["status"] == "active")
        & (~df["role"].str.contains("Manager", case=False, na=False))
    ]

    candidates = candidates.sort_values(
        "calculated_performance_score",
        ascending=False
    ).head(top_n)

    return candidates[
        [
            "employee_id",
            "full_name",
            "branch_city",
            "role",
            "tenure_months",
            "total_sales",
            "total_profit",
            "shifts_worked",
            "sales_per_shift",
            "profit_per_shift",
            "sales_per_hour",
            "calculated_performance_score",
        ]
    ].to_dict(orient="records")


def analyze_branch_health(data_dir=DATA_DIR):
    employees, branches, shifts, sales, cash, shift_requests = load_data(
        data_dir)

    branch_sales = (
        sales.groupby("branch_id")
        .agg(
            actual_sales=("total_sales_ils", "sum"),
            actual_profit=("gross_profit_ils", "sum"),
            transactions=("sale_id", "count"),
        )
        .reset_index()
    )

    active_employees = (
        employees[employees["status"] == "active"]
        .groupby("branch_id")
        .size()
        .reset_index(name="active_employees")
    )

    cash_summary = (
        cash.groupby("branch_id")
        .agg(
            cash_issues=("cash_issue", "sum"),
            avg_cash_difference=("cash_difference_ils", "mean"),
        )
        .reset_index()
    )

    df = (
        branches
        .merge(branch_sales, on="branch_id", how="left")
        .merge(active_employees, on="branch_id", how="left")
        .merge(cash_summary, on="branch_id", how="left")
    )

    fill_cols = [
        "actual_sales",
        "actual_profit",
        "transactions",
        "active_employees",
        "cash_issues",
        "avg_cash_difference",
    ]

    df[fill_cols] = df[fill_cols].fillna(0)

    df["revenue_per_employee"] = (
        df["monthly_revenue_ils"] / df["active_employees"].replace(0, 1)
    )

    df["revenue_per_sqm"] = (
        df["monthly_revenue_ils"] / df["square_meters"].replace(0, 1)
    )

    df["rent_ratio"] = (
        df["monthly_rent_ils"] / df["monthly_revenue_ils"].replace(0, 1)
    )

    df["branch_health_score"] = (
        df["revenue_per_employee"].rank(pct=True) * 30
        + df["revenue_per_sqm"].rank(pct=True) * 30
        + df["actual_profit"].rank(pct=True) * 25
        - df["rent_ratio"].rank(pct=True) * 10
        - df["cash_issues"].rank(pct=True) * 5
    ).round(2)

    return df.sort_values("branch_health_score")


def get_transfer_recommendations(data_dir=DATA_DIR, top_n=5):
    branch_health = analyze_branch_health(data_dir)
    employee_performance = calculate_employee_performance(data_dir)

    weakest_branches = branch_health.head(3)

    strong_employees = employee_performance[
        (employee_performance["status"] == "active")
        & (~employee_performance["role"].str.contains("Manager", case=False, na=False))
    ].sort_values(
        "calculated_performance_score",
        ascending=False
    ).head(top_n)

    return {
        "weakest_branches": weakest_branches[
            [
                "branch_id",
                "city",
                "region",
                "monthly_revenue_ils",
                "monthly_rent_ils",
                "active_employees",
                "revenue_per_employee",
                "revenue_per_sqm",
                "cash_issues",
                "branch_health_score",
            ]
        ].to_dict(orient="records"),

        "recommended_transfer_candidates": strong_employees[
            [
                "employee_id",
                "full_name",
                "branch_city",
                "role",
                "tenure_months",
                "total_sales",
                "total_profit",
                "sales_per_shift",
                "calculated_performance_score",
            ]
        ].to_dict(orient="records")
    }


def calculate_employee_chemistry(branch_city, target_weekday, data_dir=DATA_DIR):
    employees, branches, shifts, sales, cash, shift_requests = load_data(
        data_dir)

    branch_shifts = shifts[
        (shifts["branch_city"].str.lower() == branch_city.lower())
        & (shifts["weekday"].str.lower() == target_weekday.lower())
    ]

    if branch_shifts.empty:
        return pd.DataFrame()

    branch_id = int(branch_shifts.iloc[0]["branch_id"])

    branch_sales = sales[sales["branch_id"] == branch_id]
    branch_cash = cash[cash["branch_id"] == branch_id]

    shift_revenue = (
        branch_sales.groupby("shift_id")
        .agg(
            shift_sales=("total_sales_ils", "sum"),
            shift_profit=("gross_profit_ils", "sum"),
        )
        .reset_index()
    )

    branch_shifts = branch_shifts.merge(
        shift_revenue, on="shift_id", how="left")
    branch_shifts[["shift_sales", "shift_profit"]] = (
        branch_shifts[["shift_sales", "shift_profit"]].fillna(0)
    )

    cash_by_date = branch_cash[["date", "cash_issue"]]
    branch_shifts = branch_shifts.merge(cash_by_date, on="date", how="left")
    branch_shifts["cash_issue"] = branch_shifts["cash_issue"].fillna(False)

    pair_scores = {}

    for shift_id, group in branch_shifts.groupby("shift_id"):
        employees_in_shift = sorted(group["employee_id"].unique())

        if len(employees_in_shift) < 2:
            continue

        shift_sales = group["shift_sales"].max()
        shift_profit = group["shift_profit"].max()
        cash_issue = bool(group["cash_issue"].max())

        for a, b in combinations(employees_in_shift, 2):
            key = (a, b)

            if key not in pair_scores:
                pair_scores[key] = {
                    "employee_a": a,
                    "employee_b": b,
                    "shifts_together": 0,
                    "total_sales": 0,
                    "total_profit": 0,
                    "cash_issues": 0,
                }

            pair_scores[key]["shifts_together"] += 1
            pair_scores[key]["total_sales"] += shift_sales
            pair_scores[key]["total_profit"] += shift_profit
            pair_scores[key]["cash_issues"] += 1 if cash_issue else 0

    rows = []

    for stats in pair_scores.values():
        shifts_together = stats["shifts_together"]

        avg_sales = stats["total_sales"] / shifts_together
        avg_profit = stats["total_profit"] / shifts_together

        chemistry_score = (
            avg_sales * 0.0005
            + avg_profit * 0.0007
            + shifts_together * 5
            - stats["cash_issues"] * 10
        )

        rows.append({
            "employee_a": stats["employee_a"],
            "employee_b": stats["employee_b"],
            "shifts_together": shifts_together,
            "avg_sales_together": round(avg_sales, 2),
            "avg_profit_together": round(avg_profit, 2),
            "cash_issues_together": stats["cash_issues"],
            "chemistry_score": round(chemistry_score, 2),
        })

    chemistry_df = pd.DataFrame(rows)

    if chemistry_df.empty:
        return chemistry_df

    name_map = employees.set_index("employee_id")["full_name"].to_dict()

    chemistry_df["employee_a_name"] = chemistry_df["employee_a"].map(name_map)
    chemistry_df["employee_b_name"] = chemistry_df["employee_b"].map(name_map)

    return chemistry_df.sort_values("chemistry_score", ascending=False)


def recommend_schedule_for_branch(
    branch_city,
    target_weekday,
    data_dir=DATA_DIR,
    top_n=5
):
    employees, branches, shifts, sales, cash, shift_requests = load_data(
        data_dir)

    available = shift_requests[
        (shift_requests["branch_city"].str.lower() == branch_city.lower())
        & (shift_requests["available_day"].str.lower() == target_weekday.lower())
    ]

    if available.empty:
        return {
            "branch": branch_city,
            "weekday": target_weekday,
            "message": "No employees submitted availability for this day.",
            "recommended_pairs": [],
        }

    available_employee_ids = available["employee_id"].astype(int).tolist()

    chemistry = calculate_employee_chemistry(
        branch_city=branch_city,
        target_weekday=target_weekday,
        data_dir=data_dir
    )

    if chemistry.empty:
        performance = calculate_employee_performance(data_dir)
        fallback = performance[
            performance["employee_id"].isin(available_employee_ids)
        ].sort_values("calculated_performance_score", ascending=False).head(top_n)

        return {
            "branch": branch_city,
            "weekday": target_weekday,
            "message": "Not enough chemistry history. Recommendation is based on individual performance.",
            "recommended_employees": fallback[
                [
                    "employee_id",
                    "full_name",
                    "role",
                    "calculated_performance_score",
                    "sales_per_shift",
                ]
            ].to_dict(orient="records"),
        }

    chemistry = chemistry[
        chemistry["employee_a"].isin(available_employee_ids)
        & chemistry["employee_b"].isin(available_employee_ids)
    ]

    if chemistry.empty:
        return {
            "branch": branch_city,
            "weekday": target_weekday,
            "message": "Available employees do not have enough shared shift history.",
            "recommended_pairs": [],
        }

    top_pairs = chemistry.head(top_n)

    return {
        "branch": branch_city,
        "weekday": target_weekday,
        "message": "Recommended pairs are based on historical sales, profit, shared shifts, and cash issue penalties.",
        "recommended_pairs": top_pairs[
            [
                "employee_a",
                "employee_a_name",
                "employee_b",
                "employee_b_name",
                "shifts_together",
                "avg_sales_together",
                "avg_profit_together",
                "cash_issues_together",
                "chemistry_score",
            ]
        ].to_dict(orient="records"),
    }


if __name__ == "__main__":
    print("\nPromotion Candidates:")
    print(get_promotion_candidates())

    print("\nBranch Health / Transfer Recommendations:")
    print(get_transfer_recommendations())

    print("\nScheduling Recommendation:")
    print(
        recommend_schedule_for_branch(
            branch_city="Tel Aviv",
            target_weekday="Wednesday"
        )
    )
if __name__ == "__main__":

    print("\nLoading data...")

    employees, branches, shifts, sales, cash, shift_requests = load_data()

    print(f"Employees: {len(employees)}")
    print(f"Branches: {len(branches)}")
    print(f"Shifts: {len(shifts)}")
    print(f"Sales: {len(sales)}")
    print(f"Cash: {len(cash)}")
    print(f"Shift Requests: {len(shift_requests)}")

    print("\nPromotion Candidates:")
    print(get_promotion_candidates())

    print("\nTransfer Recommendations:")
    print(get_transfer_recommendations())

    print("\nScheduling Recommendation:")
    print(
        recommend_schedule_for_branch(
            branch_city="Tel Aviv",
            target_weekday="Wednesday"
        )
    )
if __name__ == "__main__":
    print(get_promotion_candidates())
