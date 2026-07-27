"""Deterministic Router: classifies intent and builds the tool-call plan
directly from the question, with no LLM call in between (see
docs/ai_agent_implementation_plan.md Section 5 for why this is deliberate
for v1 -- local/cloud Ollama tool-calling reliability is inconsistent, so
dispatch for this small, fixed set of use cases stays rule-based and
testable rather than model-dependent).

This is a heuristic, not a full NLU parser -- when it cannot confidently
extract what a tool needs (e.g. no employee_id anywhere in the question),
it plans zero tool calls rather than guessing, and Response Synthesis asks
a clarifying question grounded in that absence instead of fabricating an
answer.
"""
import logging
import re

from agent.observability import tracing
from services import branch_service

logger = logging.getLogger("agent.router")

_EMPLOYEE_ID_LABELED = re.compile(r"employee\s*(?:id\s*)?#?\s*(\d{2,6})", re.I)
_BARE_NUMBER = re.compile(r"\b(\d{2,6})\b")
_SCHEDULE_ID = re.compile(r"sched-\d+", re.I)
_CYCLE_ID = re.compile(r"cycle-\d+", re.I)
_BRANCH_LABELED = re.compile(r"branch\s*(?:id\s*)?#?\s*(\d{1,4})", re.I)
_BATCH_LABELED = re.compile(r"batch(?:\s*id)?\s*[:#]?\s*([\w-]{4,})", re.I)
_WEEK_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _extract_employee_ids(question):
    labeled = [int(m) for m in _EMPLOYEE_ID_LABELED.findall(question)]
    if labeled:
        seen = []
        for eid in labeled:
            if eid not in seen:
                seen.append(eid)
        return seen
    # Fall back to bare numbers only if the question is clearly about
    # employees (checked by the caller) -- avoids misreading e.g. a branch
    # id as an employee id.
    bare = [int(m) for m in _BARE_NUMBER.findall(question)]
    seen = []
    for eid in bare:
        if eid not in seen:
            seen.append(eid)
    return seen


def _extract_schedule_ids(question):
    return [m.lower() for m in _SCHEDULE_ID.findall(question)]


def _extract_cycle_id(question):
    matches = _CYCLE_ID.findall(question)
    return matches[0].lower() if matches else None


def _extract_branch_id_from_city_name(question, branch_repo=None):
    """Matches a real branch city name (Tel Aviv, Jerusalem, ...) mentioned
    in the question -- read live from branch_service, never hardcoded, so
    this stays correct if branches are added/renamed. Longest city names
    are checked first so "Rishon LeZion" isn't shadowed by a shorter
    accidental substring match.
    """
    try:
        city_map = branch_service.get_branch_city_map(branch_repo=branch_repo) if branch_repo else branch_service.get_branch_city_map()
    except Exception:  # noqa: BLE001 -- routing must never crash on a DB hiccup
        return None
    for branch_id, city in sorted(city_map.items(), key=lambda kv: -len(kv[1] or "")):
        if city and re.search(rf"\b{re.escape(city)}\b", question, re.I):
            return branch_id
    return None


def _extract_branch_id(question, state):
    labeled = _BRANCH_LABELED.search(question)
    if labeled:
        return int(labeled.group(1))
    from_city = _extract_branch_id_from_city_name(question)
    if from_city is not None:
        return from_city
    return state.get("branch_id")


def _extract_branch_city_name(question):
    """Same live lookup as _extract_branch_id_from_city_name, but returns
    the city string itself -- needed by tools keyed on branch_city (e.g.
    EmployeeChemistry) rather than branch_id.
    """
    try:
        city_map = branch_service.get_branch_city_map()
    except Exception:  # noqa: BLE001
        return None
    for city in sorted(city_map.values(), key=lambda c: -len(c or "")):
        if city and re.search(rf"\b{re.escape(city)}\b", question, re.I):
            return city
    return None


def _extract_batch_id(question):
    matches = _BATCH_LABELED.findall(question)
    return matches[0] if matches else None


def _extract_week(question, state):
    matches = _WEEK_DATE.findall(question)
    return matches[0] if matches else state.get("selected_week")


_INTENT_ORDER = [
    # compare_employees requires "employee" in the same question -- a bare
    # "compare" (e.g. "compare the alternatives...") must fall through to
    # explain_schedule instead (found via the offline evaluation suite).
    ("compare_employees", re.compile(r"\bcompare\b.*\bemployees?\b|\bemployees?\b.*\bcompare\b", re.I)),
    ("chemistry", re.compile(r"chemistry", re.I)),
    ("run_simulation", re.compile(r"\bsimulat", re.I)),
    ("generate_schedule", re.compile(r"\b(generate|create|build)\b.*\bschedule", re.I)),
    ("explain_schedule", re.compile(r"\balternative|\bschedule\b|\bcompare\b", re.I)),
    # Broadened after a real, confirmed failure: "Who has low reliability
    # score?" and even "Who has the highest overall twin score?" matched
    # NOTHING under the old narrow pattern (only "which employees",
    # "strongest", "best employees", "low confidence", "rank" were
    # covered) -- the router silently returned zero tool calls, and the
    # LLM had nothing to work with ("I don't have any employee data...").
    # This now covers the natural "who has/is low/high/lowest/highest ___
    # score" phrasing pattern, not just a few exact fixed phrases.
    ("employee_ranking", re.compile(
        r"\bwhich employees?\b"
        r"|\bwho\s+(?:has|have|is|are)\b"
        r"|\bstrongest\b|\bweakest\b|\bbest\b|\bworst\b"
        r"|\blowest\b|\bhighest\b|\btop\b|\brank(?:ing)?\b"
        r"|\blow\b[^.?!]{0,25}\b(score|confidence|reliability|sales|twin|customer|teamwork|initiative)\b"
        r"|\bhigh\b[^.?!]{0,25}\b(score|confidence|reliability|sales|twin|customer|teamwork|initiative)\b",
        re.I,
    )),
    # \bword\b requires a trailing word boundary, which fails on plurals
    # ("risks") -- every pluralizable term here uses an explicit `s?`
    # (found via the offline evaluation suite).
    ("staffing_warnings", re.compile(r"\brisks?\b|\bwarnings?\b|\bunderstaff|\bstaffing\b", re.I)),
    ("get_employee", re.compile(r"\bemployee\b|\btell me about\b", re.I)),
    # "branch summary" is a real, confirmed gap found via live testing --
    # it matched nothing (only "overview"/"workforce"/"kpi" were covered).
    ("workforce_overview", re.compile(r"\boverview\b|\bworkforce\b|\bkpi\b|\bsummary\b|\bbranch\b", re.I)),
]


def classify_intent(question):
    for intent, pattern in _INTENT_ORDER:
        if pattern.search(question):
            return intent
    return "unknown"


def build_plan(intent, question, state):
    """Returns a list of {"tool_name": str, "args": dict}. Empty list means
    the router could not build a confident plan -- synthesis must ask for
    clarification rather than call nothing and invent an answer.
    """
    if intent in ("get_employee", "employee_ranking"):
        employee_ids = _extract_employee_ids(question)
        if intent == "employee_ranking" or not employee_ids:
            branch_id = _extract_branch_id(question, state)
            return [{"tool_name": "ListEmployeesForRanking", "args": {"branch_id": branch_id}}]
        return [{"tool_name": "GetEmployee", "args": {"employee_id": employee_ids[0]}}]

    if intent == "compare_employees":
        employee_ids = _extract_employee_ids(question)
        if len(employee_ids) < 2:
            return []
        plan = [{"tool_name": "CompareEmployees", "args": {"employee_ids": employee_ids[:2]}}]
        if len(employee_ids) == 2:
            plan.append({"tool_name": "GetEmployeeChemistry", "args": {"employee_a": employee_ids[0], "employee_b": employee_ids[1]}})
        return plan

    if intent == "chemistry":
        employee_ids = _extract_employee_ids(question)
        if len(employee_ids) >= 2:
            return [{"tool_name": "GetEmployeeChemistry", "args": {"employee_a": employee_ids[0], "employee_b": employee_ids[1]}}]
        # No specific pair named -- "show me the best pairs" style question
        # (a real, confirmed gap found via live testing: this used to
        # return zero tool calls because GetEmployeeChemistry can only
        # look up ONE named pair, never browse/rank across all pairs).
        return [{"tool_name": "ListTopChemistryPairs", "args": {"branch_city": _extract_branch_city_name(question)}}]

    if intent == "generate_schedule":
        branch_id = _extract_branch_id(question, state)
        batch_id = _extract_batch_id(question)
        if not branch_id or not batch_id:
            return []
        return [{"tool_name": "GenerateSchedule", "args": {"branch_id": branch_id, "submission_batch_id": batch_id}}]

    if intent == "explain_schedule":
        schedule_ids = _extract_schedule_ids(question)
        cycle_id = _extract_cycle_id(question)
        planning_context = state.get("planning_context") or {}

        if len(schedule_ids) >= 2:
            return [{"tool_name": "CompareAlternatives", "args": {"schedule_id_a": schedule_ids[0], "schedule_id_b": schedule_ids[1]}}]
        if cycle_id:
            return [{"tool_name": "GetCycleWithSchedules", "args": {"scheduling_cycle_id": cycle_id}}]
        if len(schedule_ids) == 1:
            return [{"tool_name": "ExplainSchedule", "args": {"schedule_id": schedule_ids[0]}}]
        if planning_context.get("last_scheduling_cycle_id"):
            return [{"tool_name": "GetCycleWithSchedules", "args": {"scheduling_cycle_id": planning_context["last_scheduling_cycle_id"]}}]
        if planning_context.get("last_schedule_id"):
            return [{"tool_name": "ExplainSchedule", "args": {"schedule_id": planning_context["last_schedule_id"]}}]
        return []

    if intent == "run_simulation":
        schedule_ids = _extract_schedule_ids(question)
        planning_context = state.get("planning_context") or {}
        schedule_id = schedule_ids[0] if schedule_ids else planning_context.get("last_schedule_id")
        if not schedule_id:
            return []
        return [{"tool_name": "RunSimulation", "args": {"schedule_id": schedule_id}}]

    if intent == "staffing_warnings":
        branch_id = _extract_branch_id(question, state)
        week = _extract_week(question, state)
        if not branch_id or not week:
            return [{"tool_name": "WorkforceHealth", "args": {}}]
        return [{"tool_name": "StaffingWarnings", "args": {"branch_id": branch_id, "week_start": week}}]

    if intent == "workforce_overview":
        return [{"tool_name": "BranchSummary", "args": {"branch_id": state.get("branch_id")}}, {"tool_name": "WorkforceHealth", "args": {}}]

    return []


def run(state):
    if state.get("blocked"):
        return state

    with tracing.start_observation("classify-intent", as_type="span", input=state["question"]) as span:
        intent = classify_intent(state["question"])
        plan = build_plan(intent, state["question"], state)
        span.update(output={"intent": intent, "planned_tool_calls": plan})

    state["intent"] = intent
    state["planned_tool_calls"] = plan

    # Diagnosability: this is the exact step that silently produced "zero
    # tool calls" for questions that should have worked (see
    # docs/ -- root-caused via this log, not guessed). Logged at INFO so
    # `flask ... ` server output shows routing decisions without needing a
    # debugger every time.
    if not plan:
        logger.warning(
            "Router produced zero tool calls (question=%r, intent=%r) -- "
            "synthesis will have no data to ground an answer in.",
            state["question"], intent,
        )
    else:
        logger.info(
            "Router: question=%r -> intent=%r, tools=%s",
            state["question"], intent, [c["tool_name"] for c in plan],
        )
    return state
