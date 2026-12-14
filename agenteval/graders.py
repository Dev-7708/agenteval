"""Graders turn a model's answer into a score between 0 and 1, with a short reason.

Deterministic graders (exact, contains, regex, numeric, max_words, python_tests) are cheap and
reproducible. llm_judge uses a second model with a rubric for open-ended answers.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


@dataclass
class Grade:
    score: float          # 0.0 - 1.0
    passed: bool
    reason: str
    flags: list[str] | None = None  # e.g. ["overfit"] when visible tests pass but hidden ones fail


def _norm(text: str) -> str:
    return " ".join(text.strip().lower().split()).rstrip(".")


def grade_exact(answer: str, spec: dict[str, Any]) -> Grade:
    ok = _norm(answer) == _norm(str(spec["expected"]))
    return Grade(float(ok), ok, "exact match" if ok else f"expected {spec['expected']!r}")


def grade_contains(answer: str, spec: dict[str, Any]) -> Grade:
    wanted = spec["all"] if "all" in spec else [spec["expected"]]
    found = [w for w in wanted if _norm(str(w)) in _norm(answer)]
    score = len(found) / len(wanted)
    missing = [w for w in wanted if w not in found]
    return Grade(score, score == 1.0, "all phrases present" if not missing else f"missing {missing}")


def grade_regex(answer: str, spec: dict[str, Any]) -> Grade:
    ok = re.search(spec["pattern"], answer, re.I | re.S) is not None
    return Grade(float(ok), ok, "pattern matched" if ok else f"no match for /{spec['pattern']}/")


_NUMBER = re.compile(r"-?\d[\d,]*\.?\d*")


def grade_numeric(answer: str, spec: dict[str, Any]) -> Grade:
    """Compare the last number in the answer (the usual place for a final result) within a tolerance."""
    numbers = _NUMBER.findall(answer)
    if not numbers:
        return Grade(0.0, False, "no number in answer")
    value = float(numbers[-1].replace(",", ""))
    ok = abs(value - float(spec["expected"])) <= float(spec.get("tolerance", 1e-6))
    return Grade(float(ok), ok, f"got {value}, expected {spec['expected']}")


def grade_max_words(answer: str, spec: dict[str, Any]) -> Grade:
    count = len(answer.split())
    ok = count <= int(spec["limit"])
    return Grade(float(ok), ok, f"{count} words (limit {spec['limit']})")


def extract_code(answer: str) -> str:
    """Take the first ```python fenced block, or the whole answer if there is none."""
    match = re.search(r"```(?:python|py)?\s*\n(.*?)```", answer, re.S)
    return (match.group(1) if match else answer).strip()


def _run_tests(code: str, tests: str, timeout_s: float) -> tuple[bool, str]:
    """Run code plus assert-style tests in a separate Python process with a timeout.

    This isolates crashes and infinite loops; it is not a security sandbox, so only run trusted tasks.
    """
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "check.py"
        script.write_text(f"{code}\n\n# --- tests ---\n{tests}\nprint('ALL_TESTS_PASSED')\n")
        try:
            proc = subprocess.run([sys.executable, "-I", str(script)], cwd=tmp, capture_output=True,
                                  text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return False, f"timed out after {timeout_s}s"
    if "ALL_TESTS_PASSED" in proc.stdout:
        return True, "tests passed"
    error = (proc.stderr.strip().splitlines() or ["tests failed"])[-1]
    return False, error[:200]


def grade_python_tests(answer: str, spec: dict[str, Any]) -> Grade:
    """Score generated code on hidden tests; flag 'overfit' if it passes only the tests shown in the prompt."""
    code = extract_code(answer)
    timeout = float(spec.get("timeout_s", 10))
    hidden_ok, hidden_msg = _run_tests(code, spec["hidden_tests"], timeout)
    flags = []
    if not hidden_ok and spec.get("visible_tests"):
        visible_ok, _ = _run_tests(code, spec["visible_tests"], timeout)
        if visible_ok:
            flags.append("overfit")
    return Grade(float(hidden_ok), hidden_ok, f"hidden tests: {hidden_msg}", flags or None)


class JudgeVerdict(BaseModel):
    score: int = Field(description="1 (poor) to 5 (excellent) against the rubric")
    reasoning: str = Field(description="One or two sentences citing the rubric")


JUDGE_SYSTEM = """You are a strict evaluator. Score the answer only against the rubric, from 1 to 5.
Do not reward length or confident tone. Penalise factual errors and missed rubric points."""


def grade_llm_judge(answer: str, spec: dict[str, Any], prompt: str, judge_client, judge_model: str) -> Grade:
    """Ask a judge model for a rubric score, returned as validated structured output."""
    response = judge_client.messages.parse(
        model=judge_model,
        max_tokens=4000,
        system=JUDGE_SYSTEM,
        messages=[{"role": "user", "content":
                   f"Task given to the model:\n{prompt}\n\nRubric:\n{spec['rubric']}\n\nModel's answer:\n{answer}"}],
        output_format=JudgeVerdict,
    )
    verdict = response.parsed_output
    score = max(1, min(5, verdict.score))
    threshold = int(spec.get("pass_at", 4))
    return Grade((score - 1) / 4, score >= threshold, f"judge {score}/5: {verdict.reasoning}")


DETERMINISTIC = {
    "exact": grade_exact, "contains": grade_contains, "regex": grade_regex,
    "numeric": grade_numeric, "max_words": grade_max_words, "python_tests": grade_python_tests,
}
