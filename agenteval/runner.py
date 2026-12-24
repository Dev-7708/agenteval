"""Run every task against a model in parallel, grade the answers, and collect results."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass

from .graders import DETERMINISTIC, Grade, grade_llm_judge
from .models import Generation, Model
from .tasks import Task


@dataclass
class Result:
    task_id: str
    category: str
    grader: str
    passed: bool
    score: float
    reason: str
    flags: list[str] | None
    answer: str
    input_tokens: int
    output_tokens: int
    latency_s: float
    error: str | None = None
    trial: int = 1

    def to_dict(self) -> dict:
        return asdict(self)


def grade(task: Task, generation: Generation, judge=None) -> Grade:
    kind = task.grader["type"]
    if generation.stop_reason == "refusal":
        return Grade(0.0, False, "model refused")
    if kind == "llm_judge":
        if judge is None:
            raise ValueError(f"task {task.id} needs an LLM judge but none was configured")
        return grade_llm_judge(generation.text, task.grader, task.prompt, judge)
    return DETERMINISTIC[kind](generation.text, task.grader)


def run_task(task: Task, model: Model, judge=None, trial: int = 1) -> Result:
    try:
        generation = model.generate(task.prompt, system=task.system)
        g = grade(task, generation, judge)
        return Result(task.id, task.category, task.grader["type"], g.passed, g.score, g.reason, g.flags,
                      generation.text, generation.input_tokens, generation.output_tokens, generation.latency_s,
                      trial=trial)
    except Exception as exc:  # one broken task must not stop the whole evaluation
        return Result(task.id, task.category, task.grader["type"], False, 0.0, "error", None, "", 0, 0, 0.0,
                      error=f"{type(exc).__name__}: {exc}", trial=trial)


def run_eval(tasks: list[Task], model: Model, judge=None, workers: int = 4, trials: int = 1) -> list[Result]:
    """Run every task `trials` times. Results come back grouped by task, in task-file order."""
    jobs = [(task, trial) for task in tasks for trial in range(1, trials + 1)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda job: run_task(job[0], model, judge, job[1]), jobs))
