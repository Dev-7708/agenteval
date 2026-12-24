"""Summarise results: pass rates with a confidence interval, flaky tasks, flags, latency, and a Markdown report.

A task can be run several times (trials). Its pass rate is the share of trials that passed, and the
overall pass rate is the mean of the task pass rates, so every task counts equally.
"""
from __future__ import annotations

import json
import random
import statistics
from collections import defaultdict
from pathlib import Path

from .runner import Result


def task_rates(results: list[Result]) -> dict[str, float]:
    """Share of trials passed, per task, in first-seen order."""
    trials: dict[str, list[bool]] = defaultdict(list)
    for r in results:
        trials[r.task_id].append(r.passed)
    return {task_id: sum(passed) / len(passed) for task_id, passed in trials.items()}


def bootstrap_ci(rates: list[float], resamples: int = 2000, seed: int = 0) -> tuple[float, float]:
    """95% interval for the mean pass rate, by resampling tasks with replacement.

    Tasks are resampled, not single trials, because repeated trials of one task are not independent.
    The seed is fixed so the same results always give the same interval.
    """
    if not rates:
        return 0.0, 0.0
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choices(rates, k=len(rates))) for _ in range(resamples))
    return means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1]


def summarize(results: list[Result]) -> dict:
    rates = task_rates(results)
    category = {r.task_id: r.category for r in results}
    by_category: dict[str, list[float]] = defaultdict(list)
    for task_id, rate in rates.items():
        by_category[category[task_id]].append(rate)
    latencies = [r.latency_s for r in results if not r.error]
    low, high = bootstrap_ci(list(rates.values()))
    return {
        "tasks": len(rates),
        "trials": max((r.trial for r in results), default=1),
        "passed": sum(rate == 1.0 for rate in rates.values()),
        "pass_rate": round(statistics.fmean(rates.values()), 3) if rates else 0.0,
        "pass_rate_ci95": [round(low, 3), round(high, 3)],
        "mean_score": round(statistics.fmean(r.score for r in results), 3) if results else 0.0,
        "errors": sum(1 for r in results if r.error),
        "flaky": [task_id for task_id, rate in rates.items() if 0 < rate < 1],
        "overfit_flags": sorted({r.task_id for r in results if r.flags and "overfit" in r.flags}),
        "by_category": {
            cat: {"tasks": len(rs), "passed": sum(rate == 1.0 for rate in rs), "pass_rate": round(statistics.fmean(rs), 3)}
            for cat, rs in sorted(by_category.items())
        },
        "latency_s": {"median": round(statistics.median(latencies), 2) if latencies else None,
                      "max": round(max(latencies), 2) if latencies else None},
        "tokens": {"input": sum(r.input_tokens for r in results), "output": sum(r.output_tokens for r in results)},
    }


def to_markdown(summary: dict, results: list[Result], model_name: str) -> str:
    low, high = summary["pass_rate_ci95"]
    trials = summary["trials"]
    lines = [f"# AgentEval report: `{model_name}`", "",
             f"**Pass rate:** {summary['pass_rate']:.0%} (95% interval {low:.0%} to {high:.0%})  ",
             f"**Tasks passed{' on every trial' if trials > 1 else ''}:** {summary['passed']}/{summary['tasks']}  ",
             f"**Trials per task:** {trials}  ",
             f"**Mean score:** {summary['mean_score']:.2f}  ",
             f"**Errors:** {summary['errors']}  ",
             f"**Median latency:** {summary['latency_s']['median']} s", "",
             "## By category", "", "| Category | Passed | Pass rate |", "|---|---|---|"]
    lines += [f"| {c} | {v['passed']}/{v['tasks']} | {v['pass_rate']:.0%} |" for c, v in summary["by_category"].items()]
    if summary["flaky"]:
        lines += ["", f"**Flaky** (passed some trials and failed others): {', '.join(summary['flaky'])}"]
    if summary["overfit_flags"]:
        lines += ["", f"**Overfitting flagged** (passed shown tests, failed hidden ones): {', '.join(summary['overfit_flags'])}"]
    lines += ["", "## Tasks", "", "| Task | Category | Grader | Result | Reason |", "|---|---|---|---|---|"]
    by_task: dict[str, list[Result]] = defaultdict(list)
    for r in results:
        by_task[r.task_id].append(r)
    for task_id, rs in by_task.items():
        passed = sum(r.passed for r in rs)
        shown = next((r for r in rs if not r.passed), rs[0])  # explain a failure if there is one
        if any(r.error for r in rs) and passed == 0:
            status = "ERROR"
        elif len(rs) == 1:
            status = "PASS" if passed else "FAIL"
        else:
            status = f"{'PASS' if passed == len(rs) else 'FAIL' if passed == 0 else 'FLAKY'} {passed}/{len(rs)}"
        reason = (shown.error or shown.reason).replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {task_id} | {shown.category} | {shown.grader} | {status} | {reason} |")
    return "\n".join(lines) + "\n"


def save(results: list[Result], summary: dict, model_name: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(
        {"model": model_name, "summary": summary, "results": [r.to_dict() for r in results]}, indent=2))
    report = out_dir / "report.md"
    report.write_text(to_markdown(summary, results, model_name))
    return report
