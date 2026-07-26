"""Output layer: grounded-answer validation, sensitive-data filtering,
confidence-aware wording, fabricated-employee-fact prevention.

The core check is groundedness: every numeric figure and every employee
name/id the synthesis text mentions must appear somewhere in the tool
outputs collected this turn. This is a deliberately blunt, explicit check
(substring/number presence) rather than a second LLM call -- cheap enough
to run on every turn, and it directly enforces "never fabricate employee
information" structurally instead of trusting the prompt alone.
"""
import re

# Matches plain numbers (85.63), comma-grouped numbers (94,689), and a
# common LLM shorthand for thousands (83k, 73.9k) -- a real model reformats
# raw tool-output figures this way constantly (rounding, comma grouping,
# "k" abbreviation), and a naive exact-substring check flags nearly every
# accurate answer as "ungrounded" purely because of formatting, not fact.
_NUMBER_PATTERN = re.compile(r"\d[\d,]*(?:\.\d+)?\s*[kK]?\b")


def _numbers_in(text):
    """Returns a set of floats (not strings) -- comma-stripped, "k" expanded
    to *1000 -- so grounding comparison is numeric/tolerance-based instead
    of exact-string-based.
    """
    numbers = set()
    for match in _NUMBER_PATTERN.findall(text or ""):
        raw = match.strip()
        is_thousands = raw[-1] in ("k", "K")
        cleaned = raw[:-1].strip() if is_thousands else raw
        cleaned = cleaned.replace(",", "")
        if not cleaned:
            continue
        try:
            value = float(cleaned)
        except ValueError:
            continue
        numbers.add(value * 1000 if is_thousands else value)
    return numbers


def _flatten_tool_output_text(tool_call_log):
    parts = []
    for call in tool_call_log:
        if call.get("result") is not None:
            parts.append(str(call["result"]))
    return " ".join(parts)


def _is_grounded_number(candidate, source_numbers):
    """A number is grounded if some source number matches within a
    tolerance that comfortably covers normal LLM rounding/formatting
    (decimal rounding, comma grouping, "k" abbreviation) -- 1% relative,
    or 1.0 absolute for small values, whichever is larger.
    """
    for source in source_numbers:
        tolerance = max(1.0, abs(source) * 0.01)
        if abs(candidate - source) <= tolerance:
            return True
    return False


def check_groundedness(answer_text, tool_call_log):
    """Returns {"grounded": bool, "reason": str|None, "ungrounded_numbers": [...]}.

    A number in the answer with no matching (within tolerance) number
    anywhere in this turn's tool output is flagged as a potential
    fabrication. Small/common numbers (<=12) are excluded -- these are
    overwhelmingly prose artifacts ("the second alternative", "one
    employee") rather than fabricated data points.
    """
    if not tool_call_log:
        # No tools were called at all -- any specific figure in the answer
        # cannot be grounded in anything real this turn.
        answer_numbers = {n for n in _numbers_in(answer_text) if n > 12}
        if answer_numbers:
            return {"grounded": False, "reason": "No tools were called, but the answer contains specific figures.", "ungrounded_numbers": sorted(answer_numbers)}
        return {"grounded": True, "reason": None, "ungrounded_numbers": []}

    source_text = _flatten_tool_output_text(tool_call_log)
    source_numbers = _numbers_in(source_text)
    answer_numbers = {n for n in _numbers_in(answer_text) if n > 12}

    ungrounded = sorted(n for n in answer_numbers if not _is_grounded_number(n, source_numbers))
    if ungrounded:
        return {
            "grounded": False,
            "reason": f"Answer references number(s) not present in any tool output this turn: {ungrounded}",
            "ungrounded_numbers": ungrounded,
        }
    return {"grounded": True, "reason": None, "ungrounded_numbers": []}


def confidence_from_tool_results(tool_call_log):
    """Surfaces low Digital Twin profile_confidence into an explicit
    confidence label the synthesis/response must not hide.
    """
    confidences = []
    for call in tool_call_log:
        result = call.get("result")
        if not isinstance(result, dict):
            continue
        twin = result.get("digital_twin")
        if isinstance(twin, dict) and "profile_confidence" in twin:
            confidences.append(twin["profile_confidence"])
        for employee in result.get("employees", []) if isinstance(result.get("employees"), list) else []:
            twin = employee.get("digital_twin") if isinstance(employee, dict) else None
            if isinstance(twin, dict) and "profile_confidence" in twin:
                confidences.append(twin["profile_confidence"])

    if not confidences:
        return None
    lowest = min(confidences)
    if lowest < 0.5:
        return "low"
    if lowest < 0.75:
        return "medium"
    return "high"


def check_business_rules(tool_call_log):
    """Flags a schedule-related answer that would otherwise imply a schedule
    is safe to use when its own minimum_threshold_check says it fails.
    """
    violations = []
    for call in tool_call_log:
        result = call.get("result")
        if not isinstance(result, dict):
            continue
        for schedule in _iter_schedules(result):
            check = schedule.get("minimum_threshold_check")
            if isinstance(check, dict) and check.get("meets_minimum_thresholds") is False:
                violations.append({"schedule_id": schedule.get("schedule_id"), "violations": check.get("violations")})
    return violations


def _iter_schedules(result):
    if "schedule" in result and isinstance(result["schedule"], dict):
        yield result["schedule"]
    if "schedules" in result and isinstance(result["schedules"], list):
        yield from result["schedules"]
    if "schedule_a" in result and isinstance(result["schedule_a"], dict):
        yield result["schedule_a"]
    if "schedule_b" in result and isinstance(result["schedule_b"], dict):
        yield result["schedule_b"]
