"""Task definitions: what to ask the model and how to grade the answer."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .graders import DETERMINISTIC

GRADER_TYPES = {"exact", "contains", "regex", "numeric", "python_tests", "llm_judge", "max_words"}


@dataclass
class Task:
    id: str
    category: str
    prompt: str
    grader: dict[str, Any]
    system: str | None = None
    tags: list[str] = field(default_factory=list)
    reference: str | None = None  # a known-good answer, used to test the grader itself


def load_tasks(path: Path) -> list[Task]:
    """Load and validate tasks from a YAML file (a list of task mappings)."""
    raw = yaml.safe_load(Path(path).read_text())
    if not isinstance(raw, list):
        raise ValueError(f"{path}: expected a list of tasks")
    tasks, seen = [], set()
    for i, item in enumerate(raw):
        for key in ("id", "category", "prompt", "grader"):
            if key not in item:
                raise ValueError(f"{path}: task #{i + 1} is missing '{key}'")
        if item["id"] in seen:
            raise ValueError(f"{path}: duplicate task id '{item['id']}'")
        if item["grader"].get("type") not in GRADER_TYPES:
            raise ValueError(f"{path}: task '{item['id']}' has unknown grader type {item['grader'].get('type')!r}")
        seen.add(item["id"])
        tasks.append(Task(id=item["id"], category=item["category"], prompt=item["prompt"].strip(),
                          grader=item["grader"], system=item.get("system"), tags=item.get("tags", []),
                          reference=str(item["reference"]) if "reference" in item else None))
    return tasks


def verify_references(tasks: list[Task]) -> tuple[int, list[str]]:
    """Run each task's reference answer through its own grader. Returns (number checked, problems).

    A grader that rejects the right answer would make every model look worse than it is, so this is
    checked before a run. Judged tasks are skipped: they need a model.
    """
    checked, problems = 0, []
    for task in tasks:
        kind = task.grader["type"]
        if task.reference is None or kind == "llm_judge":
            continue
        checked += 1
        grade = DETERMINISTIC[kind](task.reference, task.grader)
        if not grade.passed:
            problems.append(f"{task.id}: reference answer fails its own grader ({grade.reason})")
        elif kind == "python_tests" and task.grader.get("visible_tests"):
            shown = DETERMINISTIC[kind](task.reference, {**task.grader, "hidden_tests": task.grader["visible_tests"]})
            if not shown.passed:
                problems.append(f"{task.id}: reference answer fails the test shown in the prompt ({shown.reason})")
    return checked, problems
