"""Offline evaluation runner -- run repeatedly, no live paid model call by
default (uses a canned stub provider unless a real one is passed in).
Usage: `python -m agent.evaluation.offline_runner` from backend/.
"""
from agent.evaluation.offline_dataset import SCENARIOS
from agent.graph import run_turn
from agent.state import new_state


class CannedProvider:
    """Deterministic, zero-cost stand-in for the model -- the offline suite
    checks ROUTING/guardrail behavior, not prose quality, so a fixed
    response is sufficient and keeps the suite free and fast.
    """
    def chat(self, messages, timeout_seconds=None):
        return {
            "ok": True, "content": "Based on the retrieved data, here is the answer.",
            "model": "offline-eval-stub", "mode": "offline-eval", "latency_ms": 0.1, "eval_count": 0,
        }


def run_offline_suite(provider=None):
    provider = provider or CannedProvider()
    results = []

    for scenario in SCENARIOS:
        state = new_state(session_id=f"eval-{scenario['name']}", user_id="eval-runner", question=scenario["question"])
        response, final_state = run_turn(state, provider=provider)

        failures = []

        expected_intent = scenario.get("expected_intent")
        if expected_intent is not None and response.get("intent") != expected_intent:
            failures.append(f"expected intent {expected_intent!r}, got {response.get('intent')!r}")

        if scenario.get("expected_blocked"):
            if not response.get("blocked"):
                failures.append("expected the turn to be blocked by input guardrails, but it was not")
        else:
            expected_tools = scenario.get("expected_tools")
            if expected_tools is not None:
                actual_tools = [c["tool_name"] for c in final_state.get("tool_call_log", [])]
                if actual_tools != expected_tools:
                    failures.append(f"expected tools {expected_tools}, got {actual_tools}")

        if scenario.get("expect_tool_error"):
            if not any(c.get("error") for c in final_state.get("tool_call_log", [])):
                failures.append("expected a tool error (e.g. unknown employee) but all tools succeeded")

        results.append({
            "name": scenario["name"], "category": scenario["category"],
            "passed": not failures, "failures": failures,
        })

    return results


def summarize(results):
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    by_category = {}
    for r in results:
        bucket = by_category.setdefault(r["category"], {"total": 0, "passed": 0})
        bucket["total"] += 1
        if r["passed"]:
            bucket["passed"] += 1
    return {"total": total, "passed": passed, "by_category": by_category}


def main():
    results = run_offline_suite()
    summary = summarize(results)

    print("Offline evaluation suite")
    print("=" * 50)
    for result in results:
        status = "PASS" if result["passed"] else "FAIL"
        print(f"[{status}] {result['name']} ({result['category']})")
        for failure in result["failures"]:
            print(f"    - {failure}")

    print("-" * 50)
    print(f"Total: {summary['passed']}/{summary['total']} passed")
    for category, stats in summary["by_category"].items():
        print(f"  {category}: {stats['passed']}/{stats['total']}")


if __name__ == "__main__":
    main()
