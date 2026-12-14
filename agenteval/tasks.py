"""Task definitions: what to ask the model and how to grade the answer."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

GRADER_TYPES = {"exact", "contains", "regex", "numeric", "python_tests", "llm_judge", "max_words"}


@dataclass
class Task:
    id: str
    category: str
    prompt: str
    grader: dict[str, Any]
    system: str | None = None
    tags: list[str] = field(default_factory=list)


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
                          grader=item["grader"], system=item.get("system"), tags=item.get("tags", [])))
    return tasks
