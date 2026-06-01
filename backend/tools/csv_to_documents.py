import pandas as pd
from pathlib import Path


def _fmt(val):
    try:
        return f"{float(val):,.0f}"
    except (ValueError, TypeError):
        return str(val)


def _pct(part, total):
    try:
        return f"{(float(part) / float(total) * 100):.1f}%"
    except (ValueError, TypeError, ZeroDivisionError):
        return "N/A"


# ---------------------------------------------------------------------------
# BRANCHES
# ---------------------------------------------------------------------------

def generate_branches_document(df: pd.DataFrame) -> str:
    lines = ["BRANCH PERFORMANCE SUMMARY", "=" * 50, ""]

    has_revenue = "monthly_revenue_ils" in df.columns

    if has_revenue:
        avg_revenue = df["monthly_revenue_ils"].mean()
        top_branch = df.loc[df["monthly_revenue_ils"].idxmax()]
        lines.append(f"Overall average monthly revenue across all branches: {_fmt(avg_revenue)} ILS.")
        lines.append(f"The highest-performing branch is {top_branch.get('city', 'N/A')} with {_fmt(top_branch['monthly_revenue_ils'])} ILS/month.")
        lines.append("")

    for _, row in df.iterrows():
        city = row.get("city", row.get("branch_city", "N/A"))
        region = row.get("region", "N/A")
        sqm = row.get("square_meters", None)
        revenue = row.get("monthly_revenue_ils", None)
        rent = row.get("monthly_rent_ils", None)
        emp = row.get("employee_count", "N/A")

        lines.append(f"Branch: {city} ({region} region)")

        if sqm and revenue:
            rev_per_sqm = float(revenue) / float(sqm)
            lines.append(f"  Store size is {_fmt(sqm)} sqm, generating {_fmt(rev_per_sqm)} ILS per sqm monthly.")
        elif sqm:
            lines.append(f"  Store size: {_fmt(sqm)} sqm.")

        if revenue:
            lines.append(f"  Monthly revenue: {_fmt(revenue)} ILS.")
            if has_revenue:
                lines.append(f"  This is {'above' if float(revenue) >= avg_revenue else 'below'} the chain average ({_fmt(avg_revenue)} ILS).")

        if rent and revenue:
            rent_ratio = float(rent) / float(revenue) * 100
            lines.append(f"  Monthly rent: {_fmt(rent)} ILS ({rent_ratio:.1f}% of revenue).")

        lines.append(f"  Employees: {emp}.")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# EMPLOYEES
# ---------------------------------------------------------------------------

def generate_employees_document(df: pd.DataFrame) -> str:
    lines = ["EMPLOYEE PERFORMANCE SUMMARY", "=" * 50, ""]

    has_score = "performance_score" in df.columns

    if has_score:
        avg_score = df["performance_score"].mean()
        lines.append(f"Team average performance score: {avg_score:.2f}.")
        top = df.loc[df["performance_score"].idxmax()]
        lines.append(f"Top performer: {top.get('full_name', top.get('name', 'N/A'))} with a score of {top['performance_score']}.")
        lines.append("")

    ordered = df.sort_values("performance_score", ascending=False) if has_score else df

    for _, row in ordered.iterrows():
        name = row.get("full_name", row.get("name", "N/A"))
        role = row.get("role", "N/A")
        branch = row.get("branch_city", "N/A")
        score = row.get("performance_score", None)
        tenure = row.get("tenure_months", None)
        status = row.get("status", "N/A")

        lines.append(f"Employee: {name}")
        lines.append(f"  Role: {role} at the {branch} branch.")

        if score is not None and has_score:
            tier = "top performer" if float(score) >= avg_score * 1.1 else ("below average" if float(score) < avg_score * 0.9 else "average performer")
            lines.append(f"  Performance score: {score} — {tier} relative to team average ({avg_score:.2f}).")

        if tenure is not None:
            years = int(tenure) // 12
            months = int(tenure) % 12
            tenure_str = f"{years}y {months}m" if years > 0 else f"{months} months"
            lines.append(f"  Tenure: {tenure_str} with the company.")

        lines.append(f"  Status: {status}.")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# PRODUCTS
# ---------------------------------------------------------------------------

def generate_products_document(df: pd.DataFrame) -> str:
    lines = ["PRODUCT CATALOG SUMMARY", "=" * 50, ""]

    has_cost = "cost_price" in df.columns
    has_sell = "sell_price" in df.columns

    if has_cost and has_sell:
        df["_margin"] = df["sell_price"] - df["cost_price"]
        best = df.loc[df["_margin"].idxmax()]
        lines.append(f"Highest-margin product: {best.get('product_name', best.get('name', 'N/A'))} with {_fmt(best['_margin'])} ILS margin.")
        lines.append("")

    for _, row in df.iterrows():
        name = row.get("product_name", row.get("name", "N/A"))
        category = row.get("category", "N/A")
        cost = row.get("cost_price", None)
        sell = row.get("sell_price", None)

        lines.append(f"Product: {name} (category: {category})")

        if cost is not None and sell is not None:
            margin = float(sell) - float(cost)
            margin_pct = _pct(margin, sell)
            lines.append(f"  Sells for {_fmt(sell)} ILS, costs {_fmt(cost)} ILS.")
            lines.append(f"  Gross margin: {_fmt(margin)} ILS ({margin_pct} of sell price).")
        elif sell is not None:
            lines.append(f"  Sell price: {_fmt(sell)} ILS.")

        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# INVENTORY
# ---------------------------------------------------------------------------

def generate_branch_inventory_document(df: pd.DataFrame) -> str:
    lines = ["INVENTORY SUMMARY", "=" * 50, ""]

    has_stock = "stock_units" in df.columns
    has_reorder = "reorder_point" in df.columns

    if has_stock and has_reorder:
        low = df[df["stock_units"] <= df["reorder_point"]]
        ok = df[df["stock_units"] > df["reorder_point"]]
        lines.append(f"Total SKUs tracked: {len(df)}. Items needing reorder: {len(low)}. Adequately stocked: {len(ok)}.")
        lines.append("")

        if len(low) > 0:
            lines.append("Items requiring immediate replenishment:")
            for _, row in low.iterrows():
                branch = row.get("branch_id", "N/A")
                product = row.get("product_id", "N/A")
                stock = row.get("stock_units", "N/A")
                reorder = row.get("reorder_point", "N/A")
                deficit = int(reorder) - int(stock) if str(stock).isdigit() and str(reorder).isdigit() else "N/A"
                lines.append(f"  Branch {branch} / Product {product}: {stock} units in stock (reorder point: {reorder}, deficit: {deficit} units).")
            lines.append("")

        if len(ok) > 0:
            lines.append("Items with adequate stock levels:")
            for _, row in ok.iterrows():
                lines.append(f"  Branch {row.get('branch_id','N/A')} / Product {row.get('product_id','N/A')}: {row.get('stock_units','N/A')} units.")
            lines.append("")
    else:
        for _, row in df.iterrows():
            lines.append(str(row.to_dict()))
            lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# SHIFTS
# ---------------------------------------------------------------------------

def generate_shifts_document(df: pd.DataFrame) -> str:
    lines = ["SHIFT SUMMARY", "=" * 50, ""]

    if "employee_id" not in df.columns:
        return "\n".join(lines)

    total_shifts = len(df)
    lines.append(f"Total shifts recorded: {total_shifts}.")

    if "branch_id" in df.columns:
        branch_counts = df.groupby("branch_id").size().sort_values(ascending=False)
        lines.append("Shifts per branch:")
        for branch_id, count in branch_counts.items():
            lines.append(f"  Branch {branch_id}: {count} shifts ({_pct(count, total_shifts)} of total).")
    lines.append("")

    counts = (
        df.groupby("employee_id")
        .size()
        .reset_index(name="shift_count")
        .sort_values("shift_count", ascending=False)
    )
    avg_shifts = counts["shift_count"].mean()
    lines.append(f"Average shifts per employee: {avg_shifts:.1f}.")
    lines.append("")

    lines.append("Shift count by employee:")
    for _, row in counts.iterrows():
        workload = "high workload" if row["shift_count"] > avg_shifts * 1.2 else ("low workload" if row["shift_count"] < avg_shifts * 0.8 else "normal workload")
        lines.append(f"  Employee {row['employee_id']}: {row['shift_count']} shifts — {workload}.")
    lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# SHIFT REQUESTS
# ---------------------------------------------------------------------------

def generate_shift_requests_document(df: pd.DataFrame) -> str:
    lines = ["SHIFT REQUEST SUMMARY", "=" * 50, ""]

    lines.append(f"Total shift requests submitted: {len(df)}.")

    if "status" in df.columns:
        status_counts = df["status"].value_counts()
        lines.append("Breakdown by status:")
        for status, count in status_counts.items():
            lines.append(f"  {status}: {count} requests ({_pct(count, len(df))}).")
    lines.append("")

    for _, row in df.iterrows():
        emp = row.get("employee_id", "N/A")
        date = row.get("requested_date", row.get("date", "N/A"))
        status = row.get("status", "N/A")
        reason = row.get("reason", row.get("notes", None))

        lines.append(f"  Employee {emp} requested shift on {date} — status: {status}." + (f" Reason: {reason}." if reason else ""))

    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# SALES
# ---------------------------------------------------------------------------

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

    if "revenue" in summary.columns:
        total_revenue = summary["revenue"].sum()
        best = summary.loc[summary["revenue"].idxmax()]
        lines.append(f"Total chain revenue: {_fmt(total_revenue)} ILS.")
        lines.append(f"Best-performing branch by revenue: Branch {best['branch_id']} with {_fmt(best['revenue'])} ILS ({_pct(best['revenue'], total_revenue)} of chain total).")
        lines.append("")

    for _, row in summary.iterrows():
        lines.append(f"Branch {row['branch_id']}:")
        if "revenue" in row:
            lines.append(f"  Revenue: {_fmt(row['revenue'])} ILS ({_pct(row['revenue'], total_revenue)} of total).")
        if "profit" in row and "revenue" in row:
            margin = _pct(row["profit"], row["revenue"])
            lines.append(f"  Profit: {_fmt(row['profit'])} ILS (profit margin: {margin}).")
        if "quantity" in row:
            lines.append(f"  Units sold: {int(row['quantity'])}.")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CASH
# ---------------------------------------------------------------------------

def generate_daily_branch_cash_document(df: pd.DataFrame) -> str:
    lines = ["CASH RECONCILIATION SUMMARY", "=" * 50, ""]

    total_days = len(df)
    lines.append(f"Total daily cash records: {total_days}.")

    if "cash_issue" in df.columns:
        issues = df[df["cash_issue"] == True]
        clean = df[df["cash_issue"] == False]
        lines.append(f"Days with discrepancies: {len(issues)} ({_pct(len(issues), total_days)}).")
        lines.append(f"Days reconciled correctly: {len(clean)}.")
        lines.append("")

        if len(issues) > 0:
            lines.append("Discrepancy details:")
            for _, row in issues.iterrows():
                branch = row.get("branch_id", "N/A")
                date = row.get("date", "N/A")
                expected = row.get("expected_cash", None)
                actual = row.get("actual_cash", None)
                diff = row.get("cash_difference", None)

                lines.append(f"  Branch {branch} on {date}:")
                if expected and actual:
                    severity = "minor" if abs(float(diff or 0)) < 100 else ("moderate" if abs(float(diff or 0)) < 500 else "severe")
                    lines.append(f"    Expected {_fmt(expected)} ILS, found {_fmt(actual)} ILS — difference of {_fmt(diff)} ILS ({severity} discrepancy).")
                lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# REGISTRY
# ---------------------------------------------------------------------------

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
# Standalone: python csv_to_documents.py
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
    print("\nDone.")


if __name__ == "__main__":
    main()
