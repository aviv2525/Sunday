"""Platform Overview (Step 15): real-data KPIs, recent activity, and a
compact system-status summary for Sunday's landing dashboard.

Every number here is a direct read or simple aggregation over data other
services already produce -- no new business logic, no modification of the
Planning Engine, no fabricated metrics. Where a real number genuinely
doesn't exist yet (e.g. no schedule has ever been generated), the
corresponding field is None/empty, never a placeholder value.
"""
from datetime import datetime, timezone

from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.employee_repository import EmployeeRepository
from repositories.import_batch_repository import ImportBatchRepository
from repositories.shift_simulation_repository import ShiftSimulationRepository
from repositories.shift_submission_batch_repository import ShiftSubmissionBatchRepository
from repositories.weekly_schedule_recommendation_repository import WeeklyScheduleRecommendationRepository
from services.s3_data_loader import S3_BUCKET_NAME, s3_client
from tools import business_analysis_tools

RECENT_ACTIVITY_LIMIT = 8


def _check_cloud_connection():
    try:
        s3_client.list_objects_v2(Bucket=S3_BUCKET_NAME, MaxKeys=1)
        return True, None
    except Exception as exc:  # noqa: BLE001 -- this IS the health check; any failure means "disconnected"
        return False, str(exc)


def _business_performance():
    """Top products by sales/profit and branch monthly revenue -- ported
    from the retired legacy /dashboard route (the original SalesInsight-AI
    pandas-over-S3-CSV path). Reuses business_analysis_tools.load_data()
    (the same historical data source the Planning Engine already reads)
    instead of a direct S3 GET, so this stays on one shared data path.
    """
    try:
        _, branches, _, sales, _, _ = business_analysis_tools.load_data()

        grouped = (
            sales.groupby(["product_name", "category"])
            .agg(
                total_sales=("total_sales_ils", "sum"),
                total_profit=("gross_profit_ils", "sum"),
                quantity=("quantity", "sum"),
            )
            .reset_index()
        )
        top_by_sales = grouped.sort_values("total_sales", ascending=False).head(5).to_dict(orient="records")
        top_by_profit = grouped.sort_values("total_profit", ascending=False).head(5).to_dict(orient="records")
    except Exception:  # noqa: BLE001 -- historical data may not be loaded yet; show empty, not an error
        top_by_sales, top_by_profit = [], []

    try:
        branch_data = (
            branches[["city", "monthly_revenue_ils", "employee_count"]]
            .sort_values("monthly_revenue_ils", ascending=False)
        )
        branch_revenue = branch_data.to_dict(orient="records")
    except Exception:  # noqa: BLE001
        branch_revenue = []

    return {
        "top_by_sales": top_by_sales,
        "top_by_profit": top_by_profit,
        "branch_revenue": branch_revenue,
    }


def get_platform_overview(
    employee_repo=None, digital_twin_repo=None, schedule_repo=None,
    simulation_repo=None, submission_batch_repo=None, import_batch_repo=None,
):
    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()
    schedule_repo = schedule_repo or WeeklyScheduleRecommendationRepository()
    simulation_repo = simulation_repo or ShiftSimulationRepository()
    submission_batch_repo = submission_batch_repo or ShiftSubmissionBatchRepository()
    import_batch_repo = import_batch_repo or ImportBatchRepository()

    employees = employee_repo.list_all()
    twins = digital_twin_repo.list_all()
    employees_by_id = {e["employee_id"]: e for e in employees}

    active_employees = [e for e in employees if e.get("status") == "active"]
    active_twins = [t for t in twins if employees_by_id.get(t["employee_id"], {}).get("status") == "active"]

    schedules = schedule_repo.list_all()
    simulations = simulation_repo.list_all()

    selected_schedules = [s for s in schedules if s.get("status") == "selected"]
    latest_selected_schedule = max(selected_schedules, key=lambda s: s.get("created_at", ""), default=None)
    latest_schedule = max(schedules, key=lambda s: s.get("created_at", ""), default=None)
    completed_simulations = [s for s in simulations if s.get("status") == "completed"]
    latest_simulation = max(completed_simulations, key=lambda s: s.get("created_at", ""), default=None)

    # Predicted Weekly Sales: prefer the most recent completed simulation
    # (it reflects CURRENT Digital Twin data, per Step 13's design) over a
    # generated schedule's generation-time prediction.
    predicted_weekly_sales_ils, predicted_weekly_sales_source = None, None
    if latest_simulation:
        predicted_weekly_sales_ils = latest_simulation.get("predicted_weekly_sales_ils")
        predicted_weekly_sales_source = f"simulation {latest_simulation['simulation_id']}"
    elif latest_selected_schedule:
        predicted_weekly_sales_ils = latest_selected_schedule.get("predicted_weekly_sales_ils")
        predicted_weekly_sales_source = f"schedule {latest_selected_schedule['schedule_id']}"

    workforce_coverage_percentage, workforce_coverage_source = None, None
    if latest_schedule:
        workforce_coverage_percentage = latest_schedule.get("coverage_percentage")
        workforce_coverage_source = f"schedule {latest_schedule['schedule_id']}"

    workforce_risk_employees, workforce_risk_source = None, None
    if latest_simulation:
        workforce_risk_employees = latest_simulation.get("burnout_risk_score")
        workforce_risk_source = f"simulation {latest_simulation['simulation_id']} burnout risk score"

    cloud_connected, cloud_error = _check_cloud_connection()

    kpis = {
        "active_employees": len(active_employees),
        "active_digital_twins": len(active_twins),
        "weekly_schedules_generated": len(schedules),
        "simulations_run": len(simulations),
        "predicted_weekly_sales_ils": predicted_weekly_sales_ils,
        "predicted_weekly_sales_source": predicted_weekly_sales_source,
        "workforce_coverage_percentage": workforce_coverage_percentage,
        "workforce_coverage_source": workforce_coverage_source,
        "workforce_risk_burnout_score": workforce_risk_employees,
        "workforce_risk_source": workforce_risk_source,
        "cloud_sync_status": "connected" if cloud_connected else "disconnected",
    }

    # ── Recent activity: merge real timestamped events from every domain ──
    events = []
    for batch in import_batch_repo.list_all()[:RECENT_ACTIVITY_LIMIT]:
        events.append({
            "type": "weekly_performance_import", "timestamp": batch.get("processed_at"),
            "message": f"Weekly performance imported ({batch.get('rows_processed', 0)} rows)",
        })
    for batch in submission_batch_repo.list_all()[:RECENT_ACTIVITY_LIMIT]:
        events.append({
            "type": "shift_submission", "timestamp": batch.get("uploaded_at"),
            "message": f"Shift submissions uploaded for week of {batch.get('week', '—')} ({batch.get('status')})",
        })
    for schedule in schedules[:RECENT_ACTIVITY_LIMIT]:
        events.append({
            "type": "schedule_generated", "timestamp": schedule.get("created_at"),
            "message": f"Weekly schedule generated: {schedule.get('label', schedule['schedule_id'])} for {schedule.get('branch_city', '—')}",
        })
    for simulation in simulations[:RECENT_ACTIVITY_LIMIT]:
        events.append({
            "type": "simulation_run", "timestamp": simulation.get("created_at"),
            "message": f"Simulation {simulation['simulation_id']} run ({simulation.get('status')})",
        })

    events = [e for e in events if e.get("timestamp")]
    events.sort(key=lambda e: e["timestamp"], reverse=True)
    recent_activity = events[:RECENT_ACTIVITY_LIMIT]

    system_status = {
        "cloud": {"connected": cloud_connected, "detail": cloud_error},
        "planning_engine": {"active": len(schedules) > 0, "total_generated": len(schedules)},
        "simulation_engine": {"active": len(simulations) > 0, "total_run": len(simulations)},
    }

    status_counts = {}
    for employee in employees:
        status = str(employee.get("status", "")).lower()
        status_counts[status] = status_counts.get(status, 0) + 1
    employee_status = [{"status": status, "count": count} for status, count in status_counts.items()]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "kpis": kpis,
        "recent_activity": recent_activity,
        "system_status": system_status,
        "business_performance": _business_performance(),
        "employee_status": employee_status,
        "employee_total": len(employees),
    }
