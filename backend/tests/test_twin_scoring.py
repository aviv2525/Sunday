"""Tests for the pure, deterministic Digital Twin scoring module. No
DynamoDB dependency -- these run purely against the rubric file and plain
Python data structures.
"""
import json
from pathlib import Path

import pytest

from services.twin_scoring import (
    compute_category_scores,
    compute_confidence,
    compute_overall_score,
    load_rubric,
    category_score_field_name,
)

RUBRIC = load_rubric()

CATEGORIES = [
    "sales_readiness", "customer_service", "reliability", "teamwork",
    "initiative", "availability", "retention_intent", "physical_readiness",
]


def _best_answers():
    """The highest-scoring option for every question, per the rubric."""
    answers = {}
    for question_id, entry in RUBRIC["questions"].items():
        best_option = max(entry["scores"], key=entry["scores"].get)
        answers[question_id] = best_option
    return answers


def _worst_answers():
    answers = {}
    for question_id, entry in RUBRIC["questions"].items():
        worst_option = min(entry["scores"], key=entry["scores"].get)
        answers[question_id] = worst_option
    return answers


# ---------------------------------------------------------------------------
# Rubric structure (regression-lock on top of the generation-time validation)
# ---------------------------------------------------------------------------

def test_rubric_has_26_questions():
    assert len(RUBRIC["questions"]) == 26


def test_rubric_has_8_categories():
    assert sorted(RUBRIC["categories"]) == sorted(CATEGORIES)


def test_every_category_has_at_least_one_question():
    represented = {entry["category"] for entry in RUBRIC["questions"].values()}
    assert represented == set(CATEGORIES)


def test_rubric_matches_catalog_question_ids():
    catalog_path = Path(__file__).resolve().parents[1] / "config" / "questionnaire_catalog.json"
    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)
    catalog_ids = {q["question_id"] for q in catalog["questions"]}
    assert set(RUBRIC["questions"].keys()) == catalog_ids


def test_rubric_scores_match_catalog_allowed_options():
    catalog_path = Path(__file__).resolve().parents[1] / "config" / "questionnaire_catalog.json"
    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)
    for q in catalog["questions"]:
        rubric_options = set(RUBRIC["questions"][q["question_id"]]["scores"].keys())
        assert rubric_options == set(q["allowed_options"])


def test_all_rubric_scores_numeric_and_in_range():
    for question_id, entry in RUBRIC["questions"].items():
        for option, score in entry["scores"].items():
            assert isinstance(score, (int, float)) and not isinstance(score, bool)
            assert 0 <= score <= 100


# ---------------------------------------------------------------------------
# compute_category_scores
# ---------------------------------------------------------------------------

def test_compute_category_scores_returns_all_8_categories():
    scores = compute_category_scores(_best_answers())
    assert set(scores.keys()) == set(CATEGORIES)


def test_compute_category_scores_best_answers_beat_worst_answers():
    best = compute_category_scores(_best_answers())
    worst = compute_category_scores(_worst_answers())
    for category in CATEGORIES:
        # flat-scored categories may tie; every category has at least one
        # ranked question except none do (retention_intent, availability etc
        # all have >=1 ranked question), so best should be >= worst everywhere
        assert best[category] >= worst[category]


def test_compute_category_scores_is_deterministic():
    answers = _best_answers()
    first = compute_category_scores(answers)
    second = compute_category_scores(answers)
    assert first == second


def test_compute_category_scores_missing_answer_raises():
    answers = _best_answers()
    del answers["Q01"]
    with pytest.raises(ValueError):
        compute_category_scores(answers)


def test_compute_category_scores_invalid_option_raises():
    answers = _best_answers()
    answers["Q01"] = "Not a real option"
    with pytest.raises(ValueError):
        compute_category_scores(answers)


def test_flat_question_contributes_same_score_regardless_of_choice():
    # Q01 is flat (ranked=false): every option should score identically.
    entry = RUBRIC["questions"]["Q01"]
    assert entry["ranked"] is False
    values = set(entry["scores"].values())
    assert len(values) == 1


# ---------------------------------------------------------------------------
# compute_overall_score
# ---------------------------------------------------------------------------

def test_compute_overall_score_uses_scoring_config_weights():
    category_scores = {category: 80 for category in CATEGORIES}
    scoring_config = {
        "categories": {
            "sales_readiness": 0.18, "customer_service": 0.16, "reliability": 0.18,
            "teamwork": 0.14, "initiative": 0.12, "availability": 0.10,
            "retention_intent": 0.07, "physical_readiness": 0.05,
        }
    }
    # weights sum to 1.0, every category is 80 -> overall must be 80
    assert compute_overall_score(category_scores, scoring_config) == 80.0


def test_compute_overall_score_weighted_sum_with_varied_scores():
    category_scores = {
        "sales_readiness": 90, "customer_service": 70, "reliability": 80,
        "teamwork": 60, "initiative": 50, "availability": 100,
        "retention_intent": 40, "physical_readiness": 30,
    }
    scoring_config = {
        "categories": {
            "sales_readiness": 0.5, "customer_service": 0.5, "reliability": 0.0,
            "teamwork": 0.0, "initiative": 0.0, "availability": 0.0,
            "retention_intent": 0.0, "physical_readiness": 0.0,
        }
    }
    expected = 90 * 0.5 + 70 * 0.5
    assert compute_overall_score(category_scores, scoring_config) == expected


# ---------------------------------------------------------------------------
# compute_confidence
# ---------------------------------------------------------------------------

def test_compute_confidence_zero_shifts_is_exactly_035():
    assert compute_confidence(0) == 0.35


def test_compute_confidence_increases_with_shifts():
    assert compute_confidence(60) > compute_confidence(0)


def test_compute_confidence_caps_at_095():
    assert compute_confidence(10_000) == 0.95


def test_compute_confidence_matches_migrated_employee_101():
    # employee 101 (Step 5 migration): completed_shifts_total=101 -> 0.95
    assert compute_confidence(101) == 0.95


# ---------------------------------------------------------------------------
# category_score_field_name
# ---------------------------------------------------------------------------

def test_category_score_field_name():
    assert category_score_field_name("sales_readiness") == "sales_readiness_score"
