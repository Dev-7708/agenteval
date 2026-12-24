"""Compare two saved runs task by task: what got better, what got worse, and whether the change is real.

Use it before swapping a model or a prompt: `agenteval compare results/old results/new`.
"""
from __future__ import annotations

import json
from math import comb
from pathlib import Path


def load_run(path: Path) -> dict:
    """Read a run from its folder or its results.json; returns {"model", "rates": {task_id: pass rate}}."""
    path = Path(path)
    data = json.loads((path / "results.json" if path.is_dir() else path).read_text())
    passed: dict[str, list[bool]] = {}
    for r in data["results"]:
        passed.setdefault(r["task_id"], []).append(r["passed"])
    return {"model": data["model"], "rates": {task: sum(p) / len(p) for task, p in passed.items()}}


def sign_test(better: int, worse: int) -> float:
    """Two-sided exact sign test (McNemar's exact test): the chance of a split at least this uneven
    among the tasks that changed, if the two runs were really equally good."""
    changed = better + worse
    if changed == 0:
        return 1.0
    tail = sum(comb(changed, k) for k in range(min(better, worse) + 1)) / 2 ** changed
    return min(1.0, 2 * tail)


def compare(base: dict, new: dict) -> dict:
    shared = [task for task in base["rates"] if task in new["rates"]]
    improved = [t for t in shared if new["rates"][t] > base["rates"][t]]
    regressed = [t for t in shared if new["rates"][t] < base["rates"][t]]

    def mean(run: dict) -> float:
        return round(sum(run["rates"][t] for t in shared) / len(shared), 3) if shared else 0.0

    return {
        "base": base["model"], "new": new["model"], "shared_tasks": len(shared),
        "base_pass_rate": mean(base), "new_pass_rate": mean(new),
        "improved": improved, "regressed": regressed,
        "only_in_base": [t for t in base["rates"] if t not in new["rates"]],
        "only_in_new": [t for t in new["rates"] if t not in base["rates"]],
        "p_value": round(sign_test(len(improved), len(regressed)), 4),
    }


def to_markdown(diff: dict, base: dict, new: dict) -> str:
    def rate(run: dict, task: str) -> str:
        return f"{run['rates'][task]:.0%}"

    change = diff["new_pass_rate"] - diff["base_pass_rate"]
    verdict = ("too few tasks changed to tell the two runs apart" if diff["p_value"] >= 0.05
               else "a difference this one-sided is unlikely to be chance")
    lines = [f"# `{diff['base']}` -> `{diff['new']}`", "",
             f"**Pass rate:** {diff['base_pass_rate']:.0%} -> {diff['new_pass_rate']:.0%} "
             f"({change:+.0%}) on {diff['shared_tasks']} shared tasks  ",
             f"**Improved:** {len(diff['improved'])}  **Regressed:** {len(diff['regressed'])}  ",
             f"**Sign test:** p = {diff['p_value']} ({verdict})"]
    for title, tasks in (("Regressed", diff["regressed"]), ("Improved", diff["improved"])):
        if tasks:
            lines += ["", f"## {title}", "", "| Task | Before | After |", "|---|---|---|"]
            lines += [f"| {t} | {rate(base, t)} | {rate(new, t)} |" for t in tasks]
    for label, tasks in (("Only in the first run", diff["only_in_base"]), ("Only in the second run", diff["only_in_new"])):
        if tasks:
            lines += ["", f"**{label}** (not compared): {', '.join(tasks)}"]
    return "\n".join(lines) + "\n"
