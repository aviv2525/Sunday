import pandas as pd
from pathlib import Path
from tools.business_analysis_tools import (
    get_promotion_candidates,
    get_transfer_recommendations,
    recommend_schedule_for_branch,
)


def _fmt(val):
    try:
        return f"{float(val):,.2f}".rstrip("0").rstrip(".")
    except (ValueError, TypeError):
        return str(val)


def generate_branches_document(df: pd.DataFrame) -> str:
    lines = ["BRANCH PERFORMANCE SUMMARY", "=" * 50, ""]
    for _, row in df.iterrows():
        lines += [
            f"Branch: {row.get('city', row.get('branch_city', 'N/A'))}",
            f"Region: {row.get('region', 'N/A')}",
            f"Store Size: {row.get('square_meters', 'N/A')} sqm",
            f"Monthly Revenue: {_fmt(row.get('monthly_revenue_ils', 'N/A'))} ILS",
            f"Monthly Rent: {_fmt(row.get('monthly_rent_ils', 'N/A'))} ILS",
            f"Employees: {row.get('employee_count', 'N/A')}",
            "",
        ]
    return "\n".join(lines)


def generate_employees_document(df: pd.DataFrame) -> str:
    lines = ["EMPLOYEE PERFORMANCE SUMMARY", "=" * 50, ""]
    ordered = df.sort_values(
        "performance_score", ascending=False) if "performance_score" in df.columns else df
    for _, row in ordered.iterrows():
        lines += [
            f"Employee: {row.get('full_name', row.get('name', 'N/A'))}",
            f"Role: {row.get('role', 'N/A')}",
            f"Branch: {row.get('branch_city', 'N/A')}",
            f"Performance Score: {row.get('performance_score', 'N/A')}",
            f"Tenure: {row.get('tenure_months', 'N/A')} months",
            f"Status: {row.get('status', 'N/A')}",
            "",
        ]
    return "\n".join(lines)


def generate_products_document(df: pd.DataFrame) -> str:
    lines = ["PRODUCT CATALOG SUMMARY", "=" * 50, ""]
    for _, row in df.iterrows():
        lines += [
            f"Product: {row.get('product_name', row.get('name', 'N/A'))}",
            f"Category: {row.get('category', 'N/A')}",
            f"Cost Price: {_fmt(row.get('cost_price', 'N/A'))} ILS",
            f"Sell Price: {_fmt(row.get('sell_price', 'N/A'))} ILS",
            "",
        ]
    return "\n".join(lines)


def generate_branch_inventory_document(df: pd.DataFrame) -> str:
    lines = ["INVENTORY SUMMARY", "=" * 50, ""]
    if "stock_units" in df.columns and "reorder_point" in df.columns:
        low = df[df["stock_units"] <= df["reorder_point"]]
    else:
        low = df
    lines.append(f"Low-Stock Items: {len(low)}")
    lines.append("")
    for _, row in low.iterrows():
        lines += [
            f"Branch ID: {row.get('branch_id', 'N/A')}",
            f"Product ID: {row.get('product_id', 'N/A')}",
            f"Current Stock: {row.get('stock_units', 'N/A')}",
            f"Reorder Point: {row.get('reorder_point', 'N/A')}",
            "Status: Requires replenishment",
            "",
        ]
    return "\n".join(lines)


def generate_shifts_document(df: pd.DataFrame) -> str:
    lines = ["SHIFT SUMMARY", "=" * 50, ""]
    if "employee_id" in df.columns:
        counts = (
            df.groupby("employee_id")
            .size()
            .reset_index(name="shift_count")
            .sort_values("shift_count", ascending=False)
        )
        for _, row in counts.iterrows():
            lines += [
                f"Employee ID: {row['employee_id']}",
                f"Worked Shifts: {row['shift_count']}",
                "",
            ]
    return "\n".join(lines)


def generate_shift_requests_document(df: pd.DataFrame) -> str:
    lines = ["SHIFT REQUEST SUMMARY", "=" * 50, ""]
    lines.append(f"Total Requests: {len(df)}")
    if "status" in df.columns:
        for status, group in df.groupby("status"):
            lines.append(f"  {status}: {len(group)}")
    lines.append("")
    for _, row in df.iterrows():
        lines += [
            f"Employee ID: {row.get('employee_id', 'N/A')}",
            f"Date: {row.get('requested_date', row.get('date', 'N/A'))}",
            f"Status: {row.get('status', 'N/A')}",
            "",
        ]
    return "\n".join(lines)


def generate_sales_document(df: pd.DataFrame) -> str:
    lines = ["SALES SUMMARY", "=" * 50, ""]
    if "branch_id" not in df.columns:
        return "\n".join(lines)
    agg = {}
    for col in ("revenue", "profit", "quantity"):
        if col in df.columns:
            agg[col] = (col, "sum")
    if not agg:
        return "\n".join(lines)
    summary = df.groupby("branch_id").agg(**agg).reset_index()
    for _, row in summary.iterrows():
        lines.append(f"Branch ID: {row['branch_id']}")
        if "revenue" in row:
            lines.append(f"Total Revenue: {_fmt(row['revenue'])} ILS")
        if "profit" in row:
            lines.append(f"Total Profit: {_fmt(row['profit'])} ILS")
        if "quantity" in row:
            lines.append(f"Total Units Sold: {int(row['quantity'])}")
        lines.append("")
    return "\n".join(lines)


def generate_daily_branch_cash_document(df: pd.DataFrame) -> str:
    lines = ["CASH RECONCILIATION SUMMARY", "=" * 50, ""]
    if "cash_issue" in df.columns:
        issues = df[df["cash_issue"] == True]
        lines.append(f"Total Cash Issues: {len(issues)}")
        lines.append("")
        for _, row in issues.iterrows():
            lines += [
                f"Branch ID: {row.get('branch_id', 'N/A')}",
                f"Date: {row.get('date', 'N/A')}",
                f"Expected Cash: {_fmt(row.get('expected_cash', 'N/A'))} ILS",
                f"Actual Cash: {_fmt(row.get('actual_cash', 'N/A'))} ILS",
                f"Difference: {_fmt(row.get('cash_difference', 'N/A'))} ILS",
                "",
            ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# BUSINESS INSIGHTS: PROMOTION
# ---------------------------------------------------------------------------

def generate_promotion_document() -> str:
    candidates = get_promotion_candidates(top_n=5)

    lines = ["PROMOTION RECOMMENDATIONS", "=" * 50, ""]

    if not candidates:
        lines.append(
            "No promotion candidates were found based on the current data.")
        return "\n".join(lines)

    lines.append(
        "The following employees are recommended as potential candidates for promotion "
        "to branch manager based on calculated business performance, sales contribution, "
        "profit contribution, tenure, and shift history."
    )
    lines.append("")

    for index, emp in enumerate(candidates, start=1):
        lines.append(f"{index}. {emp['full_name']}")
        lines.append(f"   Current branch: {emp['branch_city']}")
        lines.append(f"   Current role: {emp['role']}")
        lines.append(f"   Tenure: {emp['tenure_months']} months")
        lines.append(
            f"   Total sales generated: {_fmt(emp['total_sales'])} ILS")
        lines.append(
            f"   Total profit generated: {_fmt(emp['total_profit'])} ILS")
        lines.append(f"   Shifts worked: {emp['shifts_worked']}")
        lines.append(
            f"   Average sales per shift: {_fmt(emp['sales_per_shift'])} ILS")
        lines.append(
            f"   Average profit per shift: {_fmt(emp['profit_per_shift'])} ILS")
        lines.append(
            f"   Calculated performance score: {emp['calculated_performance_score']}")
        lines.append(
            "   Recommendation: This employee should be considered for promotion "
            "because their calculated performance indicates strong business impact."
        )
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# BUSINESS INSIGHTS: TRANSFER / BRANCH IMPROVEMENT
# ---------------------------------------------------------------------------

def generate_transfer_document() -> str:
    insights = get_transfer_recommendations()

    weakest_branches = insights.get("weakest_branches", [])
    candidates = insights.get("recommended_transfer_candidates", [])

    lines = ["TRANSFER AND BRANCH IMPROVEMENT RECOMMENDATIONS", "=" * 50, ""]

    lines.append(
        "This document identifies weaker branches and potential employee transfer "
        "candidates based on sales, profit, rent efficiency, employee productivity, "
        "and cash reconciliation indicators."
    )
    lines.append("")

    if weakest_branches:
        lines.append("Branches requiring management attention:")
        lines.append("")

        for index, branch in enumerate(weakest_branches, start=1):
            lines.append(f"{index}. {branch['city']} branch")
            lines.append(f"   Region: {branch['region']}")
            lines.append(
                f"   Monthly revenue: {_fmt(branch['monthly_revenue_ils'])} ILS")
            lines.append(
                f"   Monthly rent: {_fmt(branch['monthly_rent_ils'])} ILS")
            lines.append(f"   Active employees: {branch['active_employees']}")
            lines.append(
                f"   Revenue per employee: {_fmt(branch['revenue_per_employee'])} ILS")
            lines.append(
                f"   Revenue per square meter: {_fmt(branch['revenue_per_sqm'])} ILS")
            lines.append(f"   Cash issues: {branch['cash_issues']}")
            lines.append(
                f"   Branch health score: {branch['branch_health_score']}")
            lines.append(
                "   Recommendation: This branch should be reviewed for operational "
                "improvement, staffing support, inventory adjustments, or possible "
                "strategic changes."
            )
            lines.append("")
    else:
        lines.append("No weak branches were identified.")
        lines.append("")

    if candidates:
        lines.append("Recommended employee transfer candidates:")
        lines.append("")

        for index, emp in enumerate(candidates, start=1):
            lines.append(f"{index}. {emp['full_name']}")
            lines.append(f"   Current branch: {emp['branch_city']}")
            lines.append(f"   Current role: {emp['role']}")
            lines.append(f"   Tenure: {emp['tenure_months']} months")
            lines.append(f"   Total sales: {_fmt(emp['total_sales'])} ILS")
            lines.append(f"   Total profit: {_fmt(emp['total_profit'])} ILS")
            lines.append(
                f"   Average sales per shift: {_fmt(emp['sales_per_shift'])} ILS")
            lines.append(
                f"   Calculated performance score: {emp['calculated_performance_score']}")
            lines.append(
                "   Recommendation: This employee may have a positive impact if transferred "
                "to a weaker branch, especially if the target branch needs stronger sales performance."
            )
            lines.append("")
    else:
        lines.append("No transfer candidates were identified.")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# BUSINESS INSIGHTS: SCHEDULING / CHEMISTRY
# ---------------------------------------------------------------------------

def generate_schedule_document() -> str:
    # כרגע ברירת מחדל לדמו. בהמשך נוכל להפוך את זה דינמי לפי סניף ויום.
    recommendation = recommend_schedule_for_branch(
        branch_city="Tel Aviv",
        target_weekday="Wednesday"
    )

    lines = ["SCHEDULING AND EMPLOYEE CHEMISTRY RECOMMENDATIONS", "=" * 50, ""]

    lines.append(
        "This document provides scheduling recommendations based on historical shifts, "
        "employee availability, sales results, profit results, and cash reconciliation outcomes."
    )
    lines.append("")

    lines.append(f"Branch: {recommendation.get('branch', 'N/A')}")
    lines.append(f"Target weekday: {recommendation.get('weekday', 'N/A')}")
    lines.append(
        f"Summary: {recommendation.get('message', 'No summary available.')}")
    lines.append("")

    recommended_pairs = recommendation.get("recommended_pairs", [])
    recommended_employees = recommendation.get("recommended_employees", [])

    if recommended_pairs:
        lines.append("Recommended employee pairs:")
        lines.append("")

        for index, pair in enumerate(recommended_pairs, start=1):
            lines.append(
                f"{index}. {pair['employee_a_name']} + {pair['employee_b_name']}")
            lines.append(f"   Shifts together: {pair['shifts_together']}")
            lines.append(
                f"   Average sales together: {_fmt(pair['avg_sales_together'])} ILS")
            lines.append(
                f"   Average profit together: {_fmt(pair['avg_profit_together'])} ILS")
            lines.append(
                f"   Cash issues together: {pair['cash_issues_together']}")
            lines.append(f"   Chemistry score: {pair['chemistry_score']}")
            lines.append(
                "   Recommendation: This pair should be considered for scheduling together "
                "because their historical shifts show strong combined performance."
            )
            lines.append("")

    elif recommended_employees:
        lines.append("Recommended employees:")
        lines.append("")

        for index, emp in enumerate(recommended_employees, start=1):
            lines.append(f"{index}. {emp['full_name']}")
            lines.append(f"   Role: {emp['role']}")
            lines.append(
                f"   Calculated performance score: {emp['calculated_performance_score']}")
            lines.append(
                f"   Average sales per shift: {_fmt(emp['sales_per_shift'])} ILS")
            lines.append(
                "   Recommendation: This employee is recommended based on individual performance "
                "because there is not enough shared shift history for chemistry analysis."
            )
            lines.append("")
    else:
        lines.append(
            "No scheduling recommendation could be generated from the current data.")

    return "\n".join(lines)


GENERATORS = {
    "branches":          generate_branches_document,
    "employees":         generate_employees_document,
    "products":          generate_products_document,
    "branch_inventory":  generate_branch_inventory_document,
    "shifts":            generate_shifts_document,
    "shift_requests":    generate_shift_requests_document,
    "sales":             generate_sales_document,
    "daily_branch_cash": generate_daily_branch_cash_document,
}


# ---------------------------------------------------------------------------
# Standalone usage: python csv_to_documents.py
# ---------------------------------------------------------------------------

DATA_DIR = Path("data")
OUTPUT_DIR = Path("generated_documents")


def main():
    OUTPUT_DIR.mkdir(exist_ok=True)
    for key, fn in GENERATORS.items():
        csv_path = DATA_DIR / f"{key}.csv"
        if not csv_path.exists():
            print(f"Skipping {key} — not found")
            continue
        df = pd.read_csv(csv_path)
        text = fn(df)
        out = OUTPUT_DIR / f"{key}.txt"
        out.write_text(text, encoding="utf-8")
        print(f"Created: {out}")
        business_documents = {
            "promotion_recommendations.txt": generate_promotion_document(),
            "transfer_recommendations.txt": generate_transfer_document(),
            "schedule_recommendations.txt": generate_schedule_document(),
        }

    for filename, text in business_documents.items():
        out = OUTPUT_DIR / filename
        out.write_text(text, encoding="utf-8")
        print(f"Created: {out}")

    print("\nDone.")


if __name__ == "__main__":
    main()
