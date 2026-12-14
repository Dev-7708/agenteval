# AgentEval: an evaluation harness for LLMs

Runs a language model on a suite of tasks, grades every answer automatically, and writes a report
with pass rates by category, latency, token usage and flagged problems.

## Why

You can't improve what you can't measure. Swapping a model, a prompt or an effort setting should be
judged on a fixed task suite with reproducible graders, not on a few hand-picked examples.

## How it works

```
tasks/*.yaml ──► runner (parallel, one failure never stops the run) ──► model under test (Claude API)
                                                                            │
                     results.json + report.md ◄── summary ◄── graders ◄─────┘
```

**Graders**

| Type | Checks | Used for |
|---|---|---|
| `exact` | normalised exact match | short factual answers |
| `contains` | required phrases, partial credit | definitions |
| `regex` | answer matches a pattern | extraction, formatting |
| `numeric` | last number in the answer within a tolerance | maths, multi-step reasoning |
| `max_words` | length limit | instruction following |
| `python_tests` | runs generated code against **hidden** tests in a separate process with a timeout | coding |
| `llm_judge` | a judge model scores 1-5 against a rubric, returned as validated structured output (Pydantic) | open-ended and safety answers |

**Overfitting / reward-hacking check:** coding tasks show one example test in the prompt and grade on a
larger hidden set. Code that passes the shown test but fails the hidden ones (for example, a hard-coded
return value) is flagged `overfit` in the report.

## Tech stack

Python · LLM evaluation · LLM-as-a-judge · Anthropic Claude API (structured outputs) · Pydantic · concurrency (ThreadPoolExecutor) · subprocess sandboxing with timeouts · YAML · pytest

## Setup and use

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
ant auth login        # or: export ANTHROPIC_API_KEY=...

python -m agenteval check tasks/sample.yaml                       # validate a task file, no API calls
python -m agenteval run tasks/sample.yaml                         # results/<timestamp>/report.md
python -m agenteval run tasks/sample.yaml --model claude-haiku-5-5 --effort low
```

The sample suite has 12 tasks across reasoning, knowledge, extraction, instruction following, coding
and open-ended/safety answers, using all seven grader types.

## Tests

```bash
pytest
```

The tests use scripted models and a fake judge, so they run offline and free. They cover every grader,
the overfitting flag, timeouts for runaway code, error isolation in the runner, and the report.

Note: `python_tests` isolates crashes and infinite loops but is not a security sandbox; only run task
files you trust.
