"""The tool allowlist -- the single place that decides which callables the
agent may invoke. This is the Tool Guardrail's enforcement point (see
agent/guardrails/tool_guardrails.py): a tool name not in this registry can
never be called, no matter what the router/planner produces. Category
("read_only" | "planning" | "publish") drives both the UI's "AI is reading
Digital Twins / generating a schedule" activity indicator and the hard
rule that no publish-capable tool is exposed in this phase.
"""
from agent.tools import business_tools, employee_tools, planning_tools

READ_ONLY = "read_only"
PLANNING = "planning"
PUBLISH = "publish"


TOOL_REGISTRY = {
    "GetEmployee": {
        "fn": employee_tools.get_employee,
        "category": READ_ONLY,
        "required_args": ["employee_id"],
        "activity_label": "Reading Digital Twins",
    },
    "CompareEmployees": {
        "fn": employee_tools.compare_employees,
        "category": READ_ONLY,
        "required_args": ["employee_ids"],
        "activity_label": "Comparing employees",
    },
    "ListEmployeesForRanking": {
        "fn": employee_tools.list_employees_for_ranking,
        "category": READ_ONLY,
        "required_args": [],
        "activity_label": "Reading Digital Twins",
    },
    "GetEmployeeChemistry": {
        "fn": employee_tools.get_employee_chemistry,
        "category": READ_ONLY,
        "required_args": ["employee_a", "employee_b"],
        "activity_label": "Reading Employee Chemistry",
    },
    "ListTopChemistryPairs": {
        "fn": employee_tools.list_top_employee_chemistry_pairs,
        "category": READ_ONLY,
        "required_args": [],
        "activity_label": "Reading Employee Chemistry",
    },
    "GenerateSchedule": {
        "fn": planning_tools.generate_schedule,
        "category": PLANNING,
        "required_args": ["branch_id", "submission_batch_id"],
        "activity_label": "Generating schedules",
    },
    "ExplainSchedule": {
        "fn": planning_tools.explain_schedule,
        "category": READ_ONLY,
        "required_args": ["schedule_id"],
        "activity_label": "Reading schedule alternatives",
    },
    "CompareAlternatives": {
        "fn": planning_tools.compare_alternatives,
        "category": READ_ONLY,
        "required_args": ["schedule_id_a", "schedule_id_b"],
        "activity_label": "Comparing schedule alternatives",
    },
    "GetCycleWithSchedules": {
        "fn": planning_tools.get_cycle_with_schedules,
        "category": READ_ONLY,
        "required_args": ["scheduling_cycle_id"],
        "activity_label": "Reading schedule alternatives",
    },
    "RunSimulation": {
        "fn": planning_tools.run_simulation,
        "category": PLANNING,
        "required_args": ["schedule_id"],
        "activity_label": "Running simulations",
    },
    "BranchSummary": {
        "fn": business_tools.branch_summary,
        "category": READ_ONLY,
        "required_args": [],
        "activity_label": "Reading workforce overview",
    },
    "WorkforceHealth": {
        "fn": business_tools.workforce_health,
        "category": READ_ONLY,
        "required_args": [],
        "activity_label": "Reading workforce overview",
    },
    "StaffingWarnings": {
        "fn": business_tools.staffing_warnings,
        "category": READ_ONLY,
        "required_args": ["branch_id", "week_start"],
        "activity_label": "Reading workforce overview",
    },
}

# Hard rule enforced structurally, not by convention: no tool in this
# registry is capable of publishing a schedule. Publishing stays a
# human-approved n8n workflow (no tool here ever calls a "published" state
# transition or writes to completed-shift history).
assert all(spec["category"] in (READ_ONLY, PLANNING) for spec in TOOL_REGISTRY.values())


def get_tool(name):
    return TOOL_REGISTRY.get(name)


def is_allowed(name):
    return name in TOOL_REGISTRY
