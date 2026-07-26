"""Employee-facing agent tools. Every function here calls existing
repositories directly (the same ones app.py's routes already use) -- never
a second copy of business logic, and never historical CSV analysis. Per
the approved design: employee-specific answers come from the current
runtime state in DynamoDB (Employees, DigitalTwins), not S3/CSV history.
"""
from repositories.digital_twin_repository import DigitalTwinRepository
from repositories.employee_chemistry_repository import EmployeeChemistryRepository, pair_key
from repositories.employee_repository import EmployeeRepository

from agent.tools.errors import ToolNotFoundError, ToolValidationError


def get_employee(employee_id, employee_repo=None, digital_twin_repo=None):
    """Returns the current employee record + Digital Twin snapshot, straight
    from DynamoDB. Raises ToolNotFoundError if the employee doesn't exist --
    the agent must never invent an employee record.
    """
    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()

    try:
        employee_id = int(employee_id)
    except (TypeError, ValueError):
        raise ToolValidationError(f"employee_id must be an integer, got {employee_id!r}")

    employee = employee_repo.get(employee_id)
    if employee is None:
        raise ToolNotFoundError(f"No employee found with employee_id {employee_id}")

    twin = digital_twin_repo.get(employee_id)
    return {"employee": employee, "digital_twin": twin}


def compare_employees(employee_ids, employee_repo=None, digital_twin_repo=None):
    """Side-by-side retrieval for 2+ employees. No new backend endpoint --
    a direct composition over get_employee(), per the instruction to prefer
    composing existing capabilities over inventing duplicate endpoints.
    """
    if not employee_ids or len(employee_ids) < 2:
        raise ToolValidationError("compare_employees requires at least 2 employee_ids")

    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()

    return {"employees": [
        get_employee(employee_id, employee_repo=employee_repo, digital_twin_repo=digital_twin_repo)
        for employee_id in employee_ids
    ]}


# Fields actually useful for a ranking/filtering question. The raw
# employee + twin records carry many more fields (tenure, age, gender,
# timestamps, ...); sending all of that for potentially 70+ employees
# bloated the LLM context to ~69,000 characters for a single question
# (confirmed live) -- slow and wasteful for zero benefit, since ranking
# questions never need those fields.
_RANKING_EMPLOYEE_FIELDS = ("employee_id", "full_name", "role", "branch_city", "status")
_RANKING_TWIN_FIELDS = (
    # preferred_shift lives on the Digital Twin record, not the Employee
    # record -- it was previously listed under _RANKING_EMPLOYEE_FIELDS by
    # mistake, so `e.get("preferred_shift")` always silently returned None
    # and every ranking answer wrongly reported "no shift preference data
    # available" (confirmed live: real data has 44 Evening / 26 Morning
    # preferences across 71 twins).
    "preferred_shift",
    "overall_twin_score", "sales_readiness_score", "customer_service_score", "reliability_score",
    "teamwork_score", "initiative_score", "availability_score", "retention_intent_score",
    "physical_readiness_score", "profile_confidence",
)


def list_employees_for_ranking(role=None, branch_id=None, employee_repo=None, digital_twin_repo=None):
    """Supports questions like "which employees are strongest for evening
    shifts" / "which employees have low-confidence twins" -- returns every
    active employee's twin snapshot so the synthesis step can rank/filter
    using only real, retrieved scores (it must never invent a ranking
    criterion the twin data doesn't actually carry). Trimmed to the fields
    a ranking question could plausibly need -- see _RANKING_*_FIELDS.
    """
    employee_repo = employee_repo or EmployeeRepository()
    digital_twin_repo = digital_twin_repo or DigitalTwinRepository()

    employees = [e for e in employee_repo.list_all() if e.get("status") == "active"]
    if branch_id is not None:
        employees = [e for e in employees if e.get("branch_id") == int(branch_id)]
    if role is not None:
        employees = [e for e in employees if e.get("role") == role]

    twins_by_id = {t["employee_id"]: t for t in digital_twin_repo.list_all()}
    return {"employees": [
        {
            "employee": {k: e.get(k) for k in _RANKING_EMPLOYEE_FIELDS},
            "digital_twin": (
                {k: twins_by_id[e["employee_id"]].get(k) for k in _RANKING_TWIN_FIELDS}
                if twins_by_id.get(e["employee_id"]) else None
            ),
        }
        for e in employees
    ]}


def list_top_employee_chemistry_pairs(branch_city=None, limit=10, chemistry_repo=None):
    """Supports "show me the best employee pairs by chemistry" -- a real,
    confirmed gap found via live testing: GetEmployeeChemistry only answers
    "what's the chemistry between X and Y", it cannot browse/rank pairs.
    Reads the same persisted EmployeeChemistry runtime entity, never
    recomputed from historical CSV.
    """
    chemistry_repo = chemistry_repo or EmployeeChemistryRepository()
    records = chemistry_repo.list_all()
    if branch_city:
        records = [r for r in records if r.get("branch_city") == branch_city]
    records = sorted(records, key=lambda r: r.get("chemistry_score", 0), reverse=True)
    return {"pairs": records[:limit], "branch_city": branch_city, "total_candidates": len(records)}


def get_employee_chemistry(employee_a, employee_b, chemistry_repo=None):
    """Reads the persisted EmployeeChemistry runtime entity directly --
    never recomputed from historical CSV. Chemistry is stored per
    (pair, branch_city, weekday) context, so this returns every context
    the pair has a recorded score for.
    """
    if employee_a is None or employee_b is None:
        raise ToolValidationError("get_employee_chemistry requires employee_a and employee_b")

    chemistry_repo = chemistry_repo or EmployeeChemistryRepository()
    key = pair_key(int(employee_a), int(employee_b))
    records = [r for r in chemistry_repo.list_all() if r["pair_key"] == key]

    if not records:
        return {"found": False, "pair_key": key, "contexts": []}
    return {"found": True, "pair_key": key, "contexts": records}
