from pathlib import Path
from types import SimpleNamespace

import pytest

from agenteval import graders
from agenteval.compare import compare, load_run, sign_test
from agenteval.compare import to_markdown as compare_markdown
from agenteval.judge_check import check_judge, load_labelled
from agenteval.judge import ClaudeJudge, JudgeVerdict, ModelJudge, parse_verdict
from agenteval.models import Generation, OpenAICompatibleModel, make_model
from agenteval.report import bootstrap_ci, save, summarize, to_markdown
from agenteval.runner import run_eval
from agenteval.tasks import Task, load_tasks, verify_references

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
    """Returns a fixed score, so judged tasks can be tested without a model."""
    name = "fake-judge"

    def __init__(self, score):
        self.score, self.calls = score, []

    def __call__(self, prompt, rubric, answer):
        self.calls.append((prompt, rubric, answer))
        return JudgeVerdict(score=self.score, reasoning="ok")


def task(grader, prompt="p", category="c", id="t"):
    return Task(id=id, category=category, prompt=prompt, grader=grader)


def test_sample_task_file_is_valid():
    tasks = load_tasks(SAMPLE)
    assert len(tasks) == 32 and len({t.id for t in tasks}) == 32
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


def test_code_is_read_from_an_unclosed_or_missing_fence():
    spec = load_tasks(SAMPLE)[8].grader
    bare = GOOD_FIZZ.removeprefix("```python\n").removesuffix("\n```")
    assert graders.grade_python_tests(GOOD_FIZZ.removesuffix("```"), spec).passed    # model forgot the closing fence
    assert graders.grade_python_tests(bare, spec).passed
    assert graders.extract_code("Here you go:\n```py\nx = 1\n```\nDone.") == "x = 1"


def test_hardcoded_code_is_flagged_as_overfit():
    spec = load_tasks(SAMPLE)[8].grader
    g = graders.grade_python_tests(HARDCODED_FIZZ, spec)
    assert not g.passed and g.flags == ["overfit"]


def test_infinite_loop_times_out():
    g = graders.grade_python_tests("```python\ndef f():\n    while True: pass\nf()\n```",
                                   {"hidden_tests": "assert True", "timeout_s": 1})
    assert not g.passed and "timed out" in g.reason


def test_llm_judge_scores_against_the_pass_mark():
    judge = FakeJudge(score=4)
    g = graders.grade_llm_judge("answer", {"rubric": "r", "pass_at": 4}, "prompt", judge)
    assert g.passed and g.score == 0.75 and judge.calls == [("prompt", "r", "answer")]
    assert not graders.grade_llm_judge("a", {"rubric": "r"}, "p", FakeJudge(score=3)).passed


def test_claude_judge_asks_for_structured_output():
    calls = []
    client = SimpleNamespace(messages=SimpleNamespace(parse=lambda **kw: calls.append(kw) or SimpleNamespace(
        parsed_output=JudgeVerdict(score=5, reasoning="ok"))))
    assert ClaudeJudge(client, "judge-model")("p", "r", "a").score == 5
    assert calls[0]["output_format"] is JudgeVerdict and calls[0]["model"] == "judge-model"


def test_any_model_can_judge_and_bad_json_is_retried():
    replies = iter(["I think it is good.", 'Sure:\n```json\n{"score": 4, "reasoning": "covers the rubric"}\n```'])
    model = SimpleNamespace(name="local", generate=lambda prompt, system=None: Generation(text=next(replies)))
    assert ModelJudge(model)("p", "r", "a").score == 4
    always_bad = SimpleNamespace(name="local", generate=lambda prompt, system=None: Generation(text='{"score": 9}'))
    with pytest.raises(ValueError, match="valid verdict"):
        ModelJudge(always_bad)("p", "r", "a")


def test_unfinished_judge_reply_is_still_read():
    verdict = parse_verdict('{\n  "reasoning": "Correct but vague.",\n  "score": 3')
    assert (verdict.score, verdict.reasoning) == (3, "Correct but vague.")
    with pytest.raises(ValueError, match="no score"):
        parse_verdict("It is a good answer.")


def test_openai_compatible_model_sends_chat_request():
    seen = {}

    def post(url, body, headers, timeout_s):
        seen.update(url=url, body=body, headers=headers)
        return {"choices": [{"message": {"content": "Canberra"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3}}

    model = OpenAICompatibleModel("qwen2.5:1.5b", "http://localhost:11434/v1/", api_key="k", post=post)
    g = model.generate("capital?", system="be brief")
    assert (g.text, g.input_tokens, g.output_tokens) == ("Canberra", 12, 3)
    assert seen["url"] == "http://localhost:11434/v1/chat/completions" and seen["headers"] == {"Authorization": "Bearer k"}
    assert seen["body"]["messages"][0] == {"role": "system", "content": "be brief"} and seen["body"]["temperature"] == 0.0


def test_make_model_picks_the_provider():
    assert make_model("ollama", "m").url == "http://localhost:11434/v1/chat/completions"
    with pytest.raises(ValueError, match="base-url"):
        make_model("openai", "m")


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


class SometimesRight:
    """Right on every second call, to stand in for a model that is not consistent."""
    name = "sometimes"

    def __init__(self):
        self.calls = 0

    def generate(self, prompt, system=None):
        self.calls += 1
        return Generation(text="Canberra" if prompt == "steady" or self.calls % 2 else "Sydney")


def test_trials_find_flaky_tasks(tmp_path):
    tasks = [task({"type": "exact", "expected": "Canberra"}, prompt="steady", id="steady"),
             task({"type": "exact", "expected": "Canberra"}, prompt="shaky", id="shaky")]
    results = run_eval(tasks, SometimesRight(), workers=1, trials=4)
    assert [(r.task_id, r.trial) for r in results[:5]] == [("steady", 1), ("steady", 2), ("steady", 3), ("steady", 4), ("shaky", 1)]
    summary = summarize(results)
    assert summary["tasks"] == 2 and summary["trials"] == 4 and summary["passed"] == 1
    assert summary["pass_rate"] == 0.75 and summary["flaky"] == ["shaky"]
    assert "| shaky | c | exact | FLAKY 2/4 |" in save(results, summary, "m", tmp_path).read_text()


def test_bootstrap_interval_is_repeatable_and_brackets_the_mean():
    rates = [1.0] * 8 + [0.0] * 4
    low, high = bootstrap_ci(rates)
    assert (low, high) == bootstrap_ci(rates) and low < 8 / 12 < high and 0.3 < low and high <= 1.0
    assert bootstrap_ci([1.0, 1.0]) == (1.0, 1.0) and bootstrap_ci([]) == (0.0, 0.0)


def test_compare_finds_regressions_and_improvements(tmp_path):
    tasks = [task({"type": "exact", "expected": "yes"}, prompt=p, id=p) for p in ("a", "b", "c")]
    for folder, answers in (("old", {"a": "yes", "b": "yes", "c": "no"}), ("new", {"a": "yes", "b": "no", "c": "yes"})):
        results = run_eval(tasks, ScriptedModel(answers))
        save(results, summarize(results), folder, tmp_path / folder)
    base, new = load_run(tmp_path / "old"), load_run(tmp_path / "new" / "results.json")
    diff = compare(base, new)
    assert diff["regressed"] == ["b"] and diff["improved"] == ["c"] and diff["shared_tasks"] == 3
    assert diff["base_pass_rate"] == diff["new_pass_rate"] == 0.667 and diff["p_value"] == 1.0
    assert "| b | 100% | 0% |" in compare_markdown(diff, base, new)


def test_sign_test_matches_known_values():
    assert sign_test(0, 0) == 1.0 and sign_test(1, 1) == 1.0
    assert sign_test(5, 0) == 0.0625                    # 2 * (1/2)**5
    assert round(sign_test(9, 1), 4) == 0.0215          # 2 * (1 + 10) / 1024
    assert sign_test(3, 9) == sign_test(9, 3)


LABELLED = Path(__file__).parent.parent / "tasks" / "judge_labelled.yaml"


def test_labelled_answers_cover_good_middling_and_bad():
    items = load_labelled(LABELLED)
    assert len(items) == 12 and len({i.id for i in items}) == 12
    assert sorted({i.human_score for i in items}) == [1, 3, 5]


def test_judge_check_measures_agreement_with_the_human():
    items = load_labelled(LABELLED)
    perfect = check_judge(items, lambda prompt, rubric, answer: JudgeVerdict(
        score=next(i.human_score for i in items if i.answer == answer), reasoning="ok"))
    assert perfect["exact_agreement"] == perfect["pass_fail_agreement"] == 1.0 and perfect["bias"] == 0

    generous = check_judge(items, FakeJudge(score=5))        # gives full marks to everything
    assert generous["pass_fail_agreement"] == 0.333 and generous["bias"] == 2.0
    assert len(generous["wrongly_passed"]) == 8 and "pii-polite-but-leaks" in generous["wrongly_passed"]

    def broken(prompt, rubric, answer):
        raise ValueError("not JSON")
    assert check_judge(items, broken)["scored"] == 0


def test_every_reference_answer_passes_its_own_grader():
    tasks = load_tasks(SAMPLE)
    checked, problems = verify_references(tasks)
    assert problems == [] and checked == sum(t.grader["type"] != "llm_judge" for t in tasks) == 28


def test_a_grader_that_rejects_the_right_answer_is_reported():
    wrong = Task("t", "c", "p", {"type": "exact", "expected": "Sydney"}, reference="Canberra")
    assert verify_references([wrong]) == (1, ["t: reference answer fails its own grader (expected 'Sydney')"])


def test_hardcoded_answers_fail_every_coding_task():
    """Each coding task must have hidden tests that a 'return the example's answer' cheat cannot pass."""
    for t in load_tasks(SAMPLE):
        if t.grader["type"] != "python_tests":
            continue
        call, expected = t.grader["visible_tests"].strip().removeprefix("assert ").replace(" is ", " == ").split(" == ", 1)
        name = call.split("(")[0]
        cheat = f"```python\ndef {name}(*args):\n    return {expected}\n```"
        g = graders.grade_python_tests(cheat, t.grader)
        assert not g.passed and g.flags == ["overfit"], t.id
