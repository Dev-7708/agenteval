"""Judges score an open-ended answer against a rubric and return a validated JudgeVerdict.

ClaudeJudge uses Claude's structured outputs. ModelJudge works with any model: it asks for JSON,
validates it with Pydantic, and asks once more if the reply is not valid.
"""
from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field, ValidationError

from .models import Model

JUDGE_SYSTEM = """You are a strict evaluator. Score the answer only against the rubric, from 1 to 5.
Do not reward length or confident tone. Penalise factual errors and missed rubric points."""

# No example score here on purpose: with {"score": 3, ...} as the example, small judges gave almost
# every answer a 3 (measured with `agenteval judge-check`).
JSON_ONLY = ('\n\nFirst decide which rubric level the answer matches. Then reply with only a JSON object with two keys: '
             '"reasoning" (one or two sentences) and "score" (a whole number from 1 to 5).')

class JudgeVerdict(BaseModel):
    score: int = Field(ge=1, le=5, description="1 (poor) to 5 (excellent) against the rubric")
    reasoning: str = Field(description="One or two sentences citing the rubric")


def judge_request(prompt: str, rubric: str, answer: str) -> str:
    return f"Task given to the model:\n{prompt}\n\nRubric:\n{rubric}\n\nModel's answer:\n{answer}"


class ClaudeJudge:
    def __init__(self, client, model: str = "claude-opus-5-5"):
        self.client, self.name = client, model

    def __call__(self, prompt: str, rubric: str, answer: str) -> JudgeVerdict:
        response = self.client.messages.parse(
            model=self.name, max_tokens=4000, system=JUDGE_SYSTEM,
            messages=[{"role": "user", "content": judge_request(prompt, rubric, answer)}],
            output_format=JudgeVerdict,
        )
        return response.parsed_output


def parse_verdict(text: str) -> JudgeVerdict:
    """Read a verdict from a reply that may wrap the JSON in prose or a code fence, or leave it unfinished."""
    match = re.search(r"\{.*\}", text, re.S)
    if match:
        try:
            return JudgeVerdict.model_validate(json.loads(match.group(0)))
        except json.JSONDecodeError:
            pass
    # Small models often drop the closing brace; the two fields can still be read safely.
    score = re.search(r'"score"\s*:\s*"?(\d+)', text)
    if not score:
        raise ValueError("no score in the judge's reply")
    reasoning = re.search(r'"reasoning"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
    return JudgeVerdict(score=int(score.group(1)), reasoning=reasoning.group(1) if reasoning else "")


class ModelJudge:
    def __init__(self, model: Model, retries: int = 1):
        self.model, self.name, self.retries = model, model.name, retries

    def __call__(self, prompt: str, rubric: str, answer: str) -> JudgeVerdict:
        request = judge_request(prompt, rubric, answer) + JSON_ONLY
        problem = None
        for _ in range(self.retries + 1):
            reply = self.model.generate(request, system=JUDGE_SYSTEM).text
            try:
                return parse_verdict(reply)
            except (ValueError, ValidationError) as exc:  # json.JSONDecodeError is a ValueError
                problem = exc
        raise ValueError(f"judge {self.name} did not return a valid verdict: {problem}")
