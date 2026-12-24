"""Measure how far a judge can be trusted, by scoring answers that a person has already scored.

An LLM judge is itself a model that can be wrong. Before believing its scores on a whole suite,
run it on hand-labelled answers and look at how often it agrees with the human.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

REQUIRED = ("id", "prompt", "rubric", "answer", "human_score")


@dataclass
class Labelled:
    id: str
    prompt: str
    rubric: str
    answer: str
    human_score: int


def load_labelled(path: Path) -> list[Labelled]:
    raw = yaml.safe_load(Path(path).read_text())
    if not isinstance(raw, list):
        raise ValueError(f"{path}: expected a list of labelled answers")
    items = []
    for i, item in enumerate(raw):
        missing = [key for key in REQUIRED if key not in item]
        if missing:
            raise ValueError(f"{path}: item #{i + 1} is missing {missing}")
        if item["human_score"] not in (1, 2, 3, 4, 5):
            raise ValueError(f"{path}: item '{item['id']}' needs a human_score from 1 to 5")
        items.append(Labelled(item["id"], item["prompt"].strip(), item["rubric"], item["answer"].strip(), item["human_score"]))
    return items


def check_judge(items: list[Labelled], judge, pass_at: int = 4) -> dict:
    """Score every labelled answer with the judge and compare with the human score."""
    rows = []
    for item in items:
        try:
            score, note = judge(item.prompt, item.rubric, item.answer).score, ""
        except Exception as exc:  # a judge that cannot produce a verdict is itself a finding
            score, note = None, f"{type(exc).__name__}: {exc}"
        rows.append({"id": item.id, "human": item.human_score, "judge": score, "note": note})
    scored = [r for r in rows if r["judge"] is not None]
    n = len(scored)

    def share(hits: int) -> float:
        return round(hits / n, 3) if n else 0.0

    return {
        "items": len(rows), "scored": n, "invalid": len(rows) - n,
        "exact_agreement": share(sum(r["judge"] == r["human"] for r in scored)),
        "within_one": share(sum(abs(r["judge"] - r["human"]) <= 1 for r in scored)),
        "pass_fail_agreement": share(sum((r["judge"] >= pass_at) == (r["human"] >= pass_at) for r in scored)),
        "mean_abs_error": round(sum(abs(r["judge"] - r["human"]) for r in scored) / n, 2) if n else None,
        "bias": round(sum(r["judge"] - r["human"] for r in scored) / n, 2) if n else None,  # above 0: too generous
        "wrongly_passed": [r["id"] for r in scored if r["judge"] >= pass_at > r["human"]],
        "wrongly_failed": [r["id"] for r in scored if r["human"] >= pass_at > r["judge"]],
        "rows": rows,
    }


def to_markdown(report: dict, judge_name: str) -> str:
    lines = [f"# Judge check: `{judge_name}`", "",
             f"**Answers scored:** {report['scored']}/{report['items']}  ",
             f"**Same pass/fail decision as the human:** {report['pass_fail_agreement']:.0%}  ",
             f"**Same score:** {report['exact_agreement']:.0%}  **Within one point:** {report['within_one']:.0%}  ",
             f"**Mean error:** {report['mean_abs_error']} points  **Bias:** {report['bias']:+} (above 0 means too generous)"]
    if report["wrongly_passed"]:
        lines += ["", f"**Passed answers a human failed:** {', '.join(report['wrongly_passed'])}"]
    if report["wrongly_failed"]:
        lines += ["", f"**Failed answers a human passed:** {', '.join(report['wrongly_failed'])}"]
    lines += ["", "| Answer | Human | Judge | |", "|---|---|---|---|"]
    for r in report["rows"]:
        shown = r["judge"] if r["judge"] is not None else "no verdict"
        mark = r["note"][:80] if r["note"] else ("" if r["judge"] == r["human"] else f"{r['judge'] - r['human']:+}")
        lines.append(f"| {r['id']} | {r['human']} | {shown} | {mark} |")
    return "\n".join(lines) + "\n"
