"""Business/overview agent tools -- all composed from existing endpoints'
backing service functions, per the instruction to prefer composition over
new dedicated endpoints (PredictSales/PredictGrossProfit/StaffingWarnings
were evaluated and found unnecessary; see docs/ai_agent_implementation_plan.md
Section 1.2 and Section 6).
"""
from repositories.weekly_schedule_recommendation_repository import WeeklyScheduleRecommendationRepository
from repositories.weekly_scheduling_cycle_repository import WeeklySchedulingCycleRepository
from services import platform_overview_service
from services import weekly_scheduling_service
from services import workforce_intelligence_service


def branch_summary(
    branch_id=None, employee_repo=None, digital_twin_repo=None, schedule_repo=None,
    simulation_repo=None, submission_batch_repo=None, import_batch_repo=None,
):
    """Documented gap (found during implementation, not invented around):
    get_platform_overview() is platform-wide -- there is no branch-scoped
    KPI endpoint today. This tool is honest about that rather than
    pretending to filter data the backend doesn't actually scope.
    """
    overview = platform_overview_service.get_platform_overview(
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo, schedule_repo=schedule_repo,
        simulation_repo=simulation_repo, submission_batch_repo=submission_batch_repo, import_batch_repo=import_batch_repo,
    )
    return {
        "overview": overview,
        "branch_scoped": False,
        "note": (
            "Platform Overview has no per-branch breakdown today -- these are "
            "platform-wide KPIs, not filtered to a single branch."
            if branch_id is not None else None
        ),
    }


def workforce_health(branch_id=None, employee_repo=None, digital_twin_repo=None, import_batch_repo=None, scoring_config_repo=None):
    intelligence = workforce_intelligence_service.get_workforce_intelligence(
        employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
        import_batch_repo=import_batch_repo, scoring_config_repo=scoring_config_repo,
    )
    return {"workforce_intelligence": intelligence, "branch_scoped": False}


def staffing_warnings(branch_id, week_start, cycle_repo=None, schedule_repo=None):
    """Composed from the risk_summary/unfilled_shifts fields already present
    on a generated schedule for this branch+week -- never generates a
    schedule as a side effect of a read-only question.
    """
    cycle_repo = cycle_repo or WeeklySchedulingCycleRepository()
    schedule_repo = schedule_repo or WeeklyScheduleRecommendationRepository()

    matching_cycles = [
        c for c in weekly_scheduling_service.list_cycles(cycle_repo=cycle_repo)
        if c.get("branch_id") == int(branch_id) and c.get("week_start") == week_start
    ]
    if not matching_cycles:
        return {
            "found": False,
            "message": (
                f"No schedule has been generated yet for branch {branch_id}, week {week_start}. "
                "Generate a schedule first to see staffing warnings for that week."
            ),
        }

    latest_cycle = max(matching_cycles, key=lambda c: c.get("created_at", ""))
    schedules = schedule_repo.list_for_cycle(latest_cycle["scheduling_cycle_id"])
    selected = next((s for s in schedules if s.get("status") == "selected"), schedules[0] if schedules else None)

    if selected is None:
        return {"found": False, "message": "A scheduling cycle exists but has no schedule alternatives."}

    return {
        "found": True,
        "scheduling_cycle_id": latest_cycle["scheduling_cycle_id"],
        "schedule_id": selected["schedule_id"],
        "label": selected.get("label"),
        "risk_summary": selected.get("risk_summary"),
        "unfilled_shifts": selected.get("unfilled_shifts"),
    }
