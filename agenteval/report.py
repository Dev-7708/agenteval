"""Summarise results: overall and per-category pass rates, flags, latency, and a Markdown report."""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path

from .runner import Result


def summarize(results: list[Result]) -> dict:
    by_category: dict[str, list[Result]] = defaultdict(list)
    for r in results:
        by_category[r.category].append(r)
    latencies = [r.latency_s for r in results if not r.error]
    return {
        "tasks": len(results),
        "passed": sum(r.passed for r in results),
        "pass_rate": round(sum(r.passed for r in results) / len(results), 3) if results else 0.0,
        "mean_score": round(statistics.mean(r.score for r in results), 3) if results else 0.0,
        "errors": sum(1 for r in results if r.error),
        "overfit_flags": [r.task_id for r in results if r.flags and "overfit" in r.flags],
        "by_category": {
            cat: {"tasks": len(rs), "passed": sum(r.passed for r in rs),
                  "pass_rate": round(sum(r.passed for r in rs) / len(rs), 3)}
            for cat, rs in sorted(by_category.items())
        },
        "latency_s": {"median": round(statistics.median(latencies), 2) if latencies else None,
                      "max": round(max(latencies), 2) if latencies else None},
        "tokens": {"input": sum(r.input_tokens for r in results), "output": sum(r.output_tokens for r in results)},
    }


def to_markdown(summary: dict, results: list[Result], model_name: str) -> str:
    lines = [f"# AgentEval report: `{model_name}`", "",
             f"**Pass rate:** {summary['passed']}/{summary['tasks']} ({summary['pass_rate']:.0%})  ",
             f"**Mean score:** {summary['mean_score']:.2f}  ",
             f"**Errors:** {summary['errors']}  ",
             f"**Median latency:** {summary['latency_s']['median']} s", "",
             "## By category", "", "| Category | Passed | Pass rate |", "|---|---|---|"]
    lines += [f"| {c} | {v['passed']}/{v['tasks']} | {v['pass_rate']:.0%} |" for c, v in summary["by_category"].items()]
    if summary["overfit_flags"]:
        lines += ["", f"**Overfitting flagged** (passed shown tests, failed hidden ones): {', '.join(summary['overfit_flags'])}"]
    lines += ["", "## Tasks", "", "| Task | Category | Grader | Result | Reason |", "|---|---|---|---|---|"]
    for r in results:
        status = "ERROR" if r.error else ("PASS" if r.passed else "FAIL")
        reason = (r.error or r.reason).replace("|", "\\|")
        lines.append(f"| {r.task_id} | {r.category} | {r.grader} | {status} | {reason} |")
    return "\n".join(lines) + "\n"


def save(results: list[Result], summary: dict, model_name: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(
        {"model": model_name, "summary": summary, "results": [r.to_dict() for r in results]}, indent=2))
    report = out_dir / "report.md"
    report.write_text(to_markdown(summary, results, model_name))
    return report
