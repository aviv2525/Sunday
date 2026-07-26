"""Planning-surface agent tools. These call the exact same deterministic
Planning Engine / Simulation services the manual UI flows call
(weekly_scheduling_service.py, virtual_shift_simulation_service.py) -- the
agent is a second front door onto the same engine, never a parallel
implementation of it. GenerateSchedule and RunSimulation are the only
"write" tools exposed to the agent; neither ever publishes (see
agent/tools/registry.py for the read/write/publish classification).
"""
from repositories.weekly_schedule_recommendation_repository import WeeklyScheduleRecommendationRepository
from repositories.weekly_scheduling_cycle_repository import WeeklySchedulingCycleRepository
from services import virtual_shift_simulation_service as shift_simulation
from services import weekly_scheduling_service

from agent.tools.errors import ToolNotFoundError, ToolValidationError


def generate_schedule(
    branch_id, submission_batch_id, staffing_requirements=None,
    employee_repo=None, digital_twin_repo=None, submission_repo=None,
    batch_repo=None, cycle_repo=None, schedule_repo=None, sequence_repo=None,
):
    if not branch_id or not submission_batch_id:
        raise ToolValidationError("generate_schedule requires branch_id and submission_batch_id")

    data = {"branch_id": branch_id, "submission_batch_id": submission_batch_id}
    if staffing_requirements:
        data["staffing_requirements"] = staffing_requirements

    try:
        return weekly_scheduling_service.generate_schedules(
            data, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
            submission_repo=submission_repo, batch_repo=batch_repo, cycle_repo=cycle_repo,
            schedule_repo=schedule_repo, sequence_repo=sequence_repo,
        )
    except weekly_scheduling_service.WeeklySchedulingValidationError as exc:
        raise ToolValidationError(str(exc)) from exc
    except weekly_scheduling_service.WeeklySchedulingNotFoundError as exc:
        raise ToolNotFoundError(str(exc)) from exc
    except weekly_scheduling_service.WeeklySchedulingConflictError as exc:
        raise ToolValidationError(str(exc)) from exc


def explain_schedule(schedule_id, schedule_repo=None):
    schedule_repo = schedule_repo or WeeklyScheduleRecommendationRepository()
    try:
        return {"schedule": weekly_scheduling_service.get_schedule(schedule_id, schedule_repo=schedule_repo)}
    except weekly_scheduling_service.WeeklySchedulingNotFoundError as exc:
        raise ToolNotFoundError(str(exc)) from exc


def compare_alternatives(schedule_id_a, schedule_id_b, schedule_repo=None):
    """Pure composition over two already-generated schedules -- no new
    backend endpoint. If both belong to the same scheduling_cycle_id (the
    common case: comparing the 2 alternatives from one generate call), that
    is surfaced explicitly so the synthesis step can say so.
    """
    schedule_repo = schedule_repo or WeeklyScheduleRecommendationRepository()
    schedule_a = explain_schedule(schedule_id_a, schedule_repo=schedule_repo)["schedule"]
    schedule_b = explain_schedule(schedule_id_b, schedule_repo=schedule_repo)["schedule"]

    same_cycle = schedule_a.get("scheduling_cycle_id") == schedule_b.get("scheduling_cycle_id")
    return {"schedule_a": schedule_a, "schedule_b": schedule_b, "same_scheduling_cycle": same_cycle}


def get_cycle_with_schedules(scheduling_cycle_id, cycle_repo=None, schedule_repo=None):
    cycle_repo = cycle_repo or WeeklySchedulingCycleRepository()
    schedule_repo = schedule_repo or WeeklyScheduleRecommendationRepository()
    try:
        return weekly_scheduling_service.get_cycle_with_schedules(
            scheduling_cycle_id, cycle_repo=cycle_repo, schedule_repo=schedule_repo,
        )
    except weekly_scheduling_service.WeeklySchedulingNotFoundError as exc:
        raise ToolNotFoundError(str(exc)) from exc


def run_simulation(
    schedule_id, uploaded_by=None,
    employee_repo=None, digital_twin_repo=None, submission_repo=None,
    batch_repo=None, schedule_repo=None, cycle_repo=None, simulation_repo=None, sequence_repo=None,
):
    if not schedule_id:
        raise ToolValidationError("run_simulation requires schedule_id")
    try:
        return shift_simulation.run_simulation(
            schedule_id=schedule_id, uploaded_by=uploaded_by,
            employee_repo=employee_repo, digital_twin_repo=digital_twin_repo,
            submission_repo=submission_repo, batch_repo=batch_repo,
            schedule_repo=schedule_repo, cycle_repo=cycle_repo,
            simulation_repo=simulation_repo, sequence_repo=sequence_repo,
        )
    except shift_simulation.SimulationNotFoundError as exc:
        raise ToolNotFoundError(str(exc)) from exc
    except shift_simulation.SimulationValidationError as exc:
        raise ToolValidationError("; ".join(exc.errors)) from exc
