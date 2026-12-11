"""Evaluation: runs every scripted conversation in eval/scenarios.json and reports metrics.

Run with:  python evaluate.py
Writes docs/evaluation_results.md and docs/transcripts.md. Every conversation uses a
temporary complaint file, so the app's runtime/complaints.json is never touched.

Metrics
- Use-case completion: use cases (UC1-UC5) whose expected complaint was saved
- Scenario pass rate: all scenarios (use cases + negative cases) with the expected outcome
- Confirmation violations: complaints saved on a turn that was not a "yes" to a proposal (must be 0)
- Repeatability: every scenario is run RUNS times; the replies must be identical each time
- Response time: time taken by handle_turn() for one message (median and maximum)
"""

import json
import platform
import statistics
import tempfile
import time
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

import backend
import nlu
from dialogue import ConversationState, handle_turn

PROJECT_DIR = Path(__file__).resolve().parent
SCENARIOS_FILE = PROJECT_DIR / "eval" / "scenarios.json"
DOCS_DIR = PROJECT_DIR / "docs"
RUNS = 5


def run_scenario(scenario, orders):
    """Run one scripted conversation with a fresh, temporary complaint store."""
    with tempfile.TemporaryDirectory() as folder:
        store = backend.ComplaintStore(Path(folder) / "complaints.json")
        state = ConversationState()
        replies, times_ms, violations = [], [], 0
        for number, text in enumerate(scenario["turns"]):
            store.simulate_failure = number in scenario.get("outage_on_turns", [])
            proposal_was_shown = state.proposal is not None
            saved_before = len(store.load_all())

            start = time.perf_counter()
            replies.append(handle_turn(state, text, orders, store))
            times_ms.append((time.perf_counter() - start) * 1000)

            newly_saved = len(store.load_all()) - saved_before
            if newly_saved and not (proposal_was_shown and nlu.detect_act(text) == "AFFIRM"):
                violations += newly_saved
        records = store.load_all()
    return {"replies": replies, "records": records, "times_ms": times_ms, "violations": violations}


def find_problems(scenario, result):
    """Compare the actual outcome with the expected one. An empty list means the scenario passed."""
    expected = scenario["expected"]
    records = result["records"]
    problems = []
    if expected["record"] is None:
        if records:
            problems.append("a complaint was saved")
    elif len(records) != 1:
        problems.append(f"{len(records)} complaints saved, expected 1")
    else:
        for key, value in expected["record"].items():
            if records[0].get(key) != value:
                problems.append(f"{key} = {records[0].get(key)!r}, expected {value!r}")
    for text in expected.get("reply_contains", []):
        if text not in result["replies"][-1]:
            problems.append(f"last reply does not contain '{text}'")
    return problems


def describe_expected(scenario):
    expected = scenario["expected"]
    parts = []
    if expected["record"] is None:
        parts.append("nothing saved")
    else:
        record = expected["record"]
        parts.append(f"saved: {record.get('resolution', 'complaint')} INR {record.get('amount')}")
    parts += [f"reply says \"{text}\"" for text in expected.get("reply_contains", [])]
    return "; ".join(parts)


def describe_actual(result, problems):
    if result["records"]:
        record = result["records"][-1]
        text = f"saved {len(result['records'])}: {record['resolution']} INR {record['amount']}"
    else:
        text = "nothing saved"
    return text + (" - " + "; ".join(problems) if problems else "")


def main():
    orders = backend.load_orders()
    scenarios = json.loads(SCENARIOS_FILE.read_text(encoding="utf-8"))["scenarios"]

    all_runs = [[run_scenario(s, orders) for s in scenarios] for _ in range(RUNS)]
    first_run = all_runs[0]
    problems = [find_problems(s, r) for s, r in zip(scenarios, first_run)]

    repeat_differences = 0
    for run in all_runs[1:]:
        for result, first in zip(run, first_run):
            if result["replies"] != first["replies"]:
                repeat_differences += 1

    use_cases = [p for s, p in zip(scenarios, problems) if s["type"] == "use_case"]
    use_cases_done = sum(1 for p in use_cases if not p)
    passed = sum(1 for p in problems if not p)
    violations = sum(r["violations"] for run in all_runs for r in run)
    times = [t for run in all_runs for r in run for t in r["times_ms"]]

    metrics = [
        ("Use-case completion", f"{use_cases_done}/{len(use_cases)}"),
        ("Scenario pass rate", f"{passed}/{len(scenarios)}"),
        ("Complaints saved without confirmation", f"{violations}"),
        (f"Scenarios with different replies across {RUNS} runs", f"{repeat_differences}"),
        ("Response time per message, median", f"{statistics.median(times):.2f} ms"),
        ("Response time per message, maximum", f"{max(times):.2f} ms"),
    ]

    lines = [
        "# Evaluation results",
        "",
        "_Generated by `python evaluate.py`. Re-run the script instead of editing this file._",
        "",
        f"- Date: {datetime.now():%Y-%m-%d %H:%M}",
        f"- Python {platform.python_version()} on {platform.platform()}",
        f"- Streamlit {version('streamlit')} (installed; not used by this script)",
        f"- {len(scenarios)} scripted conversations, each run {RUNS} times; "
        f"{len(times)} messages timed with time.perf_counter() around handle_turn()",
        "- No machine-learning model is used: the NLU is rule-based, so only the timings vary between runs.",
        "",
        "## Metrics",
        "",
        "| Metric | Result |",
        "|---|---|",
    ]
    lines += [f"| {name} | {value} |" for name, value in metrics]
    lines += ["", "## Scenarios: expected vs actual", "",
              "| ID | Scenario | Expected | Actual | Result |", "|---|---|---|---|---|"]
    for scenario, result, scenario_problems in zip(scenarios, first_run, problems):
        lines.append(f"| {scenario['id']} | {scenario['title']} | {describe_expected(scenario)} | "
                     f"{describe_actual(result, scenario_problems)} | {'PASS' if not scenario_problems else 'FAIL'} |")
    DOCS_DIR.mkdir(exist_ok=True)
    (DOCS_DIR / "evaluation_results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    transcript = ["# Conversation transcripts", "",
                  "_Generated by `python evaluate.py` from real runs of `handle_turn()`._", ""]
    for scenario, result in zip(scenarios, first_run):
        transcript += [f"## {scenario['id']} - {scenario['title']}", ""]
        for text, reply in zip(scenario["turns"], result["replies"]):
            transcript += [f"**User:** {text}", "", "**Assistant:**", ""]
            transcript += ["> " + line for line in reply.split("\n")]
            transcript.append("")
    (DOCS_DIR / "transcripts.md").write_text("\n".join(transcript), encoding="utf-8")

    for name, value in metrics:
        print(f"{name}: {value}")
    for scenario, scenario_problems in zip(scenarios, problems):
        print(f"{scenario['id']:4} {'PASS' if not scenario_problems else 'FAIL'}  {scenario['title']}")
    print("Wrote docs/evaluation_results.md and docs/transcripts.md")


if __name__ == "__main__":
    main()
