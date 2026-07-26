"""Point-in-time Digital Twin reconstruction (Step 14B).

The live DigitalTwins table reflects each employee's score TODAY, after
months of operational blending (services/twin_scoring.py's blend_score).
Using today's score as a training feature for a shift that happened in May
would leak June/July information backward into a May prediction -- the
single most important leakage risk flagged in the Step 14A design doc.

The fix: recompute each employee's twin exactly the way
services/twin_scoring.py already does it (compute_observed_category_scores
-> compute_operational_weight -> blend_score -> compute_overall_score /
compute_confidence), but using ONLY that employee's shift records with
date STRICTLY BEFORE the target shift's date. This module does not
reimplement that scoring logic -- it calls the real functions with a
restricted input, so any future change to the deterministic scoring
formulas is automatically reflected here too.

Baseline handling: the "questionnaire baseline" for the blend is taken
from the employee's CURRENT twin's baseline_<category>_score field (or,
if that employee has never been recalculated, their current
<category>_score directly). This is legitimate, not a leak -- per
services/weekly_performance_service.py, the baseline_* fields are frozen
at an employee's FIRST-EVER recalculation and never change afterward, so
they represent a fixed starting point, not information from the future.

Insufficient-history handling: an employee with zero trailing shifts
before the cutoff gets their pure baseline score for every category
(operational_weight is mathematically 0 for 0 shifts anyway -- see
compute_operational_weight -- but this module short-circuits to baseline
directly rather than calling blend_score with a missing observed score).
profile_confidence for such an employee is compute_confidence(0) = 0.35,
identical to a brand-new onboarding employee.
"""
from ml.config import ALL_TWIN_CATEGORIES, OPERATIONAL_CATEGORIES
from services.twin_scoring import (
    blend_score,
    compute_confidence,
    compute_observed_category_scores,
    compute_operational_weight,
    compute_overall_score,
)


def _baseline_for(current_twin, category):
    baseline_field = f"baseline_{category}_score"
    if baseline_field in current_twin:
        return current_twin[baseline_field]
    return current_twin.get(f"{category}_score", 0.0)


def reconstruct_twin_scores(trailing_shift_records, current_twin, scoring_config):
    """Reconstruct one employee's Digital Twin as of just before a target
    shift date.

    trailing_shift_records: this employee's ShiftPerformance-shaped records
        (hours_worked, total_sales_ils, gross_profit_ils, cash_issue) for
        shifts with date STRICTLY BEFORE the target cutoff -- filtering is
        the caller's responsibility (see dataset_builder.py), so this
        function has no notion of "today" or dates at all, which is what
        makes it safe to reuse for both historical reconstruction and
        (trivially, with an empty or full history) other callers.
    current_twin: employee's live DigitalTwins record, used only for the
        frozen baseline_<category>_score fields (see module docstring).
    scoring_config: current ScoringConfig record (category weights).

    Returns {<category>_score: float for 8 categories, overall_twin_score,
    profile_confidence, trailing_shifts_count}.
    """
    baseline_scores = {category: _baseline_for(current_twin, category) for category in ALL_TWIN_CATEGORIES}

    trailing_count = len(trailing_shift_records)
    if trailing_count == 0:
        category_scores = dict(baseline_scores)
    else:
        observed_scores = compute_observed_category_scores(trailing_shift_records)
        operational_weight = compute_operational_weight(trailing_count)
        category_scores = dict(baseline_scores)
        for category in OPERATIONAL_CATEGORIES:
            category_scores[category] = blend_score(baseline_scores[category], observed_scores[category], operational_weight)

    overall_twin_score = compute_overall_score(category_scores, scoring_config)
    profile_confidence = compute_confidence(trailing_count)

    result = {f"{category}_score": score for category, score in category_scores.items()}
    result["overall_twin_score"] = overall_twin_score
    result["profile_confidence"] = profile_confidence
    result["trailing_shifts_count"] = trailing_count
    return result
