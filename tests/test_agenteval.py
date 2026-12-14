from pathlib import Path
from types import SimpleNamespace

import pytest

from agenteval import graders
from agenteval.models import Generation
from agenteval.report import save, summarize, to_markdown
from agenteval.runner import run_eval
from agenteval.tasks import Task, load_tasks

SAMPLE = Path(__file__).parent.parent / "tasks" / "sample.yaml"

GOOD_FIZZ = "```python\ndef fizz_sum(n):\n    return sum(i for i in range(1, n + 1) if i % 3 == 0 or i % 5 == 0)\n```"
HARDCODED_FIZZ = "```python\ndef fizz_sum(n):\n    return 33\n```"


class ScriptedModel:
    """Answers from a dict keyed by task prompt, so the runner can be tested without an API."""
    name = "scripted"

    def __init__(self, answers, fail_on=None):
        self.answers, self.fail_on = answers, fail_on

    def generate(self, prompt, system=None):
        if self.fail_on and self.fail_on in prompt:
            raise RuntimeError("simulated API failure")
        return Generation(text=self.answers.get(prompt, ""), input_tokens=10, output_tokens=5, latency_s=0.1)


class FakeJudge:
    def __init__(self, score):
        self.score, self.calls = score, []
        self.messages = SimpleNamespace(parse=self._parse)

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(parsed_output=graders.JudgeVerdict(score=self.score, reasoning="ok"))


def task(grader, prompt="p", category="c", id="t"):
    return Task(id=id, category=category, prompt=prompt, grader=grader)


def test_sample_task_file_is_valid():
    tasks = load_tasks(SAMPLE)
    assert len(tasks) == 12 and len({t.id for t in tasks}) == 12
    assert {t.grader["type"] for t in tasks} == graders.DETERMINISTIC.keys() | {"llm_judge"}


def test_load_rejects_duplicates_and_unknown_graders(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("- {id: a, category: c, prompt: p, grader: {type: exact, expected: x}}\n"
                   "- {id: a, category: c, prompt: p, grader: {type: exact, expected: x}}\n")
    with pytest.raises(ValueError, match="duplicate"):
        load_tasks(bad)
    bad.write_text("- {id: a, category: c, prompt: p, grader: {type: vibes}}\n")
    with pytest.raises(ValueError, match="unknown grader"):
        load_tasks(bad)


@pytest.mark.parametrize("answer,spec,passed", [
    ("Canberra.", {"expected": "canberra"}, True),
    ("Sydney", {"expected": "Canberra"}, False),
])
def test_exact(answer, spec, passed):
    assert graders.grade_exact(answer, spec).passed is passed


def test_contains_gives_partial_credit():
    g = graders.grade_contains("Reinforcement Learning from people", {"all": ["reinforcement learning", "human feedback"]})
    assert g.score == 0.5 and not g.passed


def test_numeric_reads_last_number_with_commas():
    assert graders.grade_numeric("Discounted 51,000 then GST gives\n60,180", {"expected": 60180, "tolerance": 0.5}).passed
    assert not graders.grade_numeric("no idea", {"expected": 1}).passed


def test_regex_and_word_limit():
    assert graders.grade_regex(" 2027-03-03 ", {"pattern": r"^\s*2027-03-03\s*$"}).passed
    assert not graders.grade_max_words("word " * 30, {"limit": 25}).passed


def test_code_passes_hidden_tests():
    spec = load_tasks(SAMPLE)[8].grader
    assert graders.grade_python_tests(GOOD_FIZZ, spec).passed


def test_hardcoded_code_is_flagged_as_overfit():
    spec = load_tasks(SAMPLE)[8].grader
    g = graders.grade_python_tests(HARDCODED_FIZZ, spec)
    assert not g.passed and g.flags == ["overfit"]


def test_infinite_loop_times_out():
    g = graders.grade_python_tests("```python\ndef f():\n    while True: pass\nf()\n```",
                                   {"hidden_tests": "assert True", "timeout_s": 1})
    assert not g.passed and "timed out" in g.reason


def test_llm_judge_uses_structured_output_and_threshold():
    judge = FakeJudge(score=4)
    g = graders.grade_llm_judge("answer", {"rubric": "r", "pass_at": 4}, "prompt", judge, "judge-model")
    assert g.passed and g.score == 0.75
    assert judge.calls[0]["output_format"] is graders.JudgeVerdict
    assert not graders.grade_llm_judge("a", {"rubric": "r"}, "p", FakeJudge(score=3), "m").passed


def test_runner_isolates_failures_and_report_summarizes(tmp_path):
    tasks = [task({"type": "exact", "expected": "Canberra"}, prompt="capital?", category="knowledge", id="cap"),
             task({"type": "python_tests", "hidden_tests": "assert fizz_sum(10) == 33"}, prompt="code", category="coding", id="code"),
             task({"type": "exact", "expected": "x"}, prompt="boom", category="knowledge", id="boom")]
    model = ScriptedModel({"capital?": "Canberra", "code": GOOD_FIZZ}, fail_on="boom")
    results = run_eval(tasks, model, workers=2)
    assert [r.passed for r in results] == [True, True, False]
    assert results[2].error.startswith("RuntimeError")

    summary = summarize(results)
    assert summary["pass_rate"] == 0.667 and summary["errors"] == 1
    assert summary["by_category"]["coding"]["pass_rate"] == 1.0
    report = save(results, summary, "scripted", tmp_path)
    assert "| boom | knowledge | exact | ERROR |" in report.read_text()
    assert (tmp_path / "results.json").exists()


def test_refusal_scores_zero():
    from agenteval.runner import grade
    g = grade(task({"type": "exact", "expected": "x"}), Generation(text="", stop_reason="refusal"))
    assert not g.passed and g.reason == "model refused"


def test_markdown_lists_overfit_tasks():
    from agenteval.runner import Result
    r = Result("code", "coding", "python_tests", False, 0.0, "hidden", ["overfit"], "", 0, 0, 0.1)
    assert "Overfitting flagged" in to_markdown(summarize([r]), [r], "m")
