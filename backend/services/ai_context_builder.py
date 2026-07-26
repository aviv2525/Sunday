"""Real-data context builder for the AI Assistant (Step 16).

Every function here pulls REAL data from existing repositories/services
(no new data, no new computation, no invented numbers) and formats it into
a compact, factual text block the LLM is instructed to explain -- never to
supplement with values of its own. This is the "retrieval" half of a
context-augmented prompt: ai_assistant_service.py decides which context_type
to fetch based on what the manager selected in the UI, then injects
whatever this module returns directly into the prompt sent to Ollama.

Reuses the exact same repositories/services every other part of Sunday
uses (EmployeeRepository, DigitalTwinRepository, weekly_scheduling_service,
virtual_shift_simulation_service, workforce_intelligence_service,
platform_overview_service) -- this module computes nothing new, it only
formats what already exists.
"""
from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.employee_repository import EmployeeRepository
from services import platform_overview_service, weekly_scheduling_service, workforce_intelligence_service
from services import virtual_shift_simulation_service as simulation_service
from services.workforce_intelligence_service import ATTENTION_CONFIDENCE_THRESHOLD, ATTENTION_RELIABILITY_THRESHOLD

CONTEXT_TYPES = ["platform", "employee", "schedule", "cycle", "simulation", "workforce"]


class ContextNotFoundError(Exception):
    pass


def _fmt_pct(value):
    return f"{value}%" if value is not None else "unknown"


def _fmt_ils(value):
    return f"₪{value:,.0f}" if value is not None else "unknown"


def build_employee_context(employee_id, employee_repo=None, digital_twin_repo=None):
    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()

    employee = employee_repo.get(int(employee_id))
    if employee is None:
        raise ContextNotFoundError(f"Employee {employee_id} not found")
    twin = digital_twin_repo.get(int(employee_id))

    lines = [
        f"Employee: {employee['full_name']} (ID {employee['employee_id']})",
        f"Role: {employee.get('role')} | Branch: {employee.get('branch_city')} | Status: {employee.get('status')}",
        f"Tenure: {employee.get('tenure_months')} months",
    ]

    if twin is None:
        lines.append("No Digital Twin exists yet for this employee (onboarding not yet complete).")
    else:
        lines.append(f"Overall Digital Twin score: {twin.get('overall_twin_score')}")
        lines.append(f"Profile confidence: {twin.get('profile_confidence')}")
        lines.append(f"Completed shifts recorded: {twin.get('completed_shifts_total', 0)}")
        lines.append("Category scores:")
        for category in ["sales_readiness", "customer_service", "reliability", "teamwork", "initiative", "availability", "retention_intent", "physical_readiness"]:
            lines.append(f"  - {category.replace('_', ' ').title()}: {twin.get(f'{category}_score')}")

        is_low_confidence = (twin.get("profile_confidence") or 1) < ATTENTION_CONFIDENCE_THRESHOLD
        is_low_reliability = (twin.get("reliability_score") or 100) < ATTENTION_RELIABILITY_THRESHOLD
        lines.append(
            f"Attention-flag rule used by the platform: profile_confidence < {ATTENTION_CONFIDENCE_THRESHOLD} "
            f"OR reliability_score < {ATTENTION_RELIABILITY_THRESHOLD}."
        )
        lines.append(
            f"This employee {'DOES' if (is_low_confidence or is_low_reliability) else 'does NOT'} currently meet that rule"
            + (f" (confidence {twin.get('profile_confidence')} < {ATTENTION_CONFIDENCE_THRESHOLD})" if is_low_confidence else "")
            + (f" (reliability {twin.get('reliability_score')} < {ATTENTION_RELIABILITY_THRESHOLD})" if is_low_reliability else "") + "."
        )
        if twin.get("sales_total_ils") is not None:
            lines.append(f"Historical totals: {_fmt_ils(twin.get('sales_total_ils'))} sales, {_fmt_ils(twin.get('gross_profit_total_ils'))} profit, {twin.get('hours_worked_total', 0)} hours worked.")

    return "\n".join(lines)


def build_schedule_context(schedule_id, schedule_repo=None):
    try:
        schedule = weekly_scheduling_service.get_schedule(schedule_id, schedule_repo=schedule_repo)
    except weekly_scheduling_service.WeeklySchedulingNotFoundError as exc:
        raise ContextNotFoundError(str(exc)) from exc

    lines = [
        f"Weekly Schedule: {schedule.get('label')} (ID {schedule['schedule_id']}), status: {schedule.get('status')}",
        f"Branch: {schedule.get('branch_city')} | Week: {schedule.get('week_start')} to {schedule.get('week_end')}",
        f"Coverage: {_fmt_pct(schedule.get('coverage_percentage'))} ({schedule.get('total_completed_assignments')}/{schedule.get('total_required_assignments')} required positions filled)",
        f"Overall schedule score: {schedule.get('overall_schedule_score')}",
        f"Predicted weekly sales: {_fmt_ils(schedule.get('predicted_weekly_sales_ils'))}",
    ]
    unfilled = schedule.get("unfilled_shifts", [])
    if unfilled:
        lines.append(f"Unfilled/understaffed shifts ({len(unfilled)}):")
        for u in unfilled[:10]:
            lines.append(f"  - {u['date']} ({u['day_of_week']}) {u['shift_type']}: {u['assigned_count']}/{u['required_employee_count']} filled")
    else:
        lines.append("Every shift is fully staffed.")

    risk = schedule.get("risk_summary", {})
    lines.append(
        f"Risk summary: avg operational risk {risk.get('average_operational_risk')}, "
        f"{risk.get('understaffed_shift_count', 0)} understaffed shift(s), {risk.get('unfilled_shift_count', 0)} fully unfilled shift(s), "
        f"{risk.get('overloaded_employee_count', 0)} overloaded employee(s), {risk.get('zero_assigned_employee_count', 0)} employee(s) with zero assigned shifts."
    )
    return "\n".join(lines)


def build_cycle_context(scheduling_cycle_id, cycle_repo=None, schedule_repo=None):
    try:
        result = weekly_scheduling_service.get_cycle_with_schedules(scheduling_cycle_id, cycle_repo=cycle_repo, schedule_repo=schedule_repo)
    except weekly_scheduling_service.WeeklySchedulingNotFoundError as exc:
        raise ContextNotFoundError(str(exc)) from exc

    cycle = result["scheduling_cycle"]
    schedules = result["schedules"]
    lines = [
        f"Scheduling Cycle {cycle['scheduling_cycle_id']}: {cycle.get('branch_city')}, week of {cycle.get('week_start')}, status {cycle.get('status')}",
        f"{len(schedules)} alternative schedule(s) were generated for this cycle:",
    ]
    for s in schedules:
        lines.append(
            f"  - {s['schedule_id']} \"{s.get('label')}\" (status: {s.get('status')}): "
            f"coverage {_fmt_pct(s.get('coverage_percentage'))}, score {s.get('overall_schedule_score')}, "
            f"predicted sales {_fmt_ils(s.get('predicted_weekly_sales_ils'))}, "
            f"avg operational risk {s.get('risk_summary', {}).get('average_operational_risk')}"
        )
    return "\n".join(lines)


def build_simulation_context(simulation_id, simulation_repo=None):
    try:
        simulation = simulation_service.get_simulation(simulation_id, simulation_repo=simulation_repo)
    except simulation_service.SimulationNotFoundError as exc:
        raise ContextNotFoundError(str(exc)) from exc

    lines = [f"Simulation {simulation['simulation_id']}, status: {simulation.get('status')}, source: {simulation.get('source')}"]
    if simulation.get("status") != "completed":
        lines.append("This simulation has not completed yet, so no prediction metrics are available.")
        return "\n".join(lines)

    lines += [
        f"Overall simulation score: {simulation.get('overall_simulation_score')}",
        f"Predicted weekly sales: {_fmt_ils(simulation.get('predicted_weekly_sales_ils'))}",
        f"Team performance score: {simulation.get('team_performance_score')}",
        f"Team chemistry score: {simulation.get('team_chemistry_score')}",
        f"Staffing coverage: {_fmt_pct(simulation.get('staffing_coverage_percentage'))}",
        f"Burnout/workload risk score: {simulation.get('burnout_risk_score')}",
        f"High-risk shifts: {len(simulation.get('high_risk_shifts', []))}",
    ]
    if simulation.get("warnings"):
        lines.append(f"Warnings recorded during validation: {len(simulation['warnings'])}")
    return "\n".join(lines)


def build_workforce_context(**kwargs):
    data = workforce_intelligence_service.get_workforce_intelligence(**kwargs)
    summary = data["summary"]
    lines = [
        f"Total employees: {summary['total_employees']}, active Digital Twins: {summary['active_digital_twins']}",
        f"Average twin confidence: {summary['average_twin_confidence']}",
        f"Employees requiring attention: {summary['employees_requiring_attention']}",
        f"Employees pending onboarding: {summary['employees_pending_onboarding']}",
    ]
    if data["requiring_attention"]:
        lines.append("Employees currently flagged for attention:")
        for e in data["requiring_attention"]:
            lines.append(f"  - {e['full_name']} (ID {e['employee_id']}): confidence {e['profile_confidence']}, reliability {e['reliability_score']}")
    if data["top_improving_employees"]:
        lines.append("Top improving employees: " + ", ".join(f"{e['full_name']} (+{e['delta']})" for e in data["top_improving_employees"]))
    if data["declining_employees"]:
        lines.append("Declining employees: " + ", ".join(f"{e['full_name']} ({e['delta']})" for e in data["declining_employees"]))
    return "\n".join(lines)


def build_platform_context(**kwargs):
    data = platform_overview_service.get_platform_overview(**kwargs)
    kpis = data["kpis"]
    lines = [
        f"Active employees: {kpis['active_employees']}, active Digital Twins: {kpis['active_digital_twins']}",
        f"Weekly schedules generated: {kpis['weekly_schedules_generated']}, simulations run: {kpis['simulations_run']}",
        f"Predicted weekly sales: {_fmt_ils(kpis['predicted_weekly_sales_ils'])} (source: {kpis['predicted_weekly_sales_source']})",
        f"Workforce coverage: {_fmt_pct(kpis['workforce_coverage_percentage'])} (source: {kpis['workforce_coverage_source']})",
        f"Workforce risk (burnout score): {kpis['workforce_risk_burnout_score']}",
        f"Cloud sync status: {kpis['cloud_sync_status']}",
    ]
    if data["recent_activity"]:
        lines.append("Recent activity:")
        for event in data["recent_activity"][:6]:
            lines.append(f"  - {event['message']}")
    return "\n".join(lines)


def build_context(context_type, context_id=None, **repos):
    if context_type == "employee":
        if not context_id:
            raise ContextNotFoundError("An employee must be selected")
        return build_employee_context(context_id, **repos)
    if context_type == "schedule":
        if not context_id:
            raise ContextNotFoundError("A schedule must be selected")
        return build_schedule_context(context_id, **repos)
    if context_type == "cycle":
        if not context_id:
            raise ContextNotFoundError("A scheduling cycle must be selected")
        return build_cycle_context(context_id, **repos)
    if context_type == "simulation":
        if not context_id:
            raise ContextNotFoundError("A simulation must be selected")
        return build_simulation_context(context_id, **repos)
    if context_type == "workforce":
        return build_workforce_context(**repos)
    return build_platform_context(**repos)
