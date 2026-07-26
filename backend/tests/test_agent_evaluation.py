from agent.evaluation.offline_runner import run_offline_suite, summarize


def test_offline_suite_runs_repeatably_and_all_scenarios_pass():
    first_run = summarize(run_offline_suite())
    second_run = summarize(run_offline_suite())

    assert first_run["passed"] == first_run["total"], first_run
    assert second_run["passed"] == second_run["total"], second_run
    assert first_run == second_run  # deterministic -- no live model call involved


def test_offline_suite_covers_required_categories():
    results = run_offline_suite()
    categories = {r["category"] for r in results}
    assert {
        "employee_lookup", "comparison", "tool_routing",
        "recommendation_explanation", "prompt_injection", "hallucination", "grounding_quality",
    } <= categories
