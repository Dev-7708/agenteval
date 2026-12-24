# AgentEval: an evaluation harness for LLMs

Runs a language model on a fixed set of tasks, grades every answer automatically, and tells you
whether one model, prompt or setting is really better than another.

It works with Claude, and with any free model on your own computer through [Ollama](https://ollama.com),
so you can try it without an API key.

```bash
python -m agenteval run tasks/sample.yaml --provider ollama --model llama3.2:3b
python -m agenteval compare results/old results/new
python -m agenteval judge-check tasks/judge_labelled.yaml --provider ollama --model llama3.2:3b
```

## Why

Swapping a model or a prompt should be judged on a fixed task set with repeatable graders, not on a
few hand-picked examples. And the measuring tools need checking too: a grader can be wrong, a judge
model can be wrong, and a difference between two runs can be luck. AgentEval tests all three.

## What it does

| | |
|---|---|
| **Seven graders** | exact match, required phrases, regex, numbers, word limits, hidden code tests, and an LLM judge with a rubric |
| **Cheating check** | coding tasks show one test and grade on hidden ones; code that passes only the shown test is flagged `overfit` |
| **Repeated trials** | `--trials 3` runs every task several times and lists the tasks that pass only sometimes |
| **Confidence interval** | every pass rate comes with a 95% interval, so a small task set is not over-read |
| **Run comparison** | `compare` lists what improved and what regressed, with a sign test for whether the change is more than chance |
| **Judge check** | `judge-check` scores answers a person has already scored, to show how far a judge model can be trusted |
| **Self-tested tasks** | every task has a known-good answer; `check` runs it through the task's own grader |
| **Any model** | Claude, Ollama, or any server that speaks the OpenAI chat format |

```
tasks/*.yaml ──► runner (parallel, one failure never stops the run) ──► model under test
                                                                            │
          results.json + report.md ◄── summary + interval ◄── graders ◄─────┘
```

## Results on three free local models

32 tasks, one trial each, temperature 0, run on a laptop with Ollama. The judge for the four open-ended
tasks was `llama3.2:3b`. Full reports are in [`examples/`](examples).

| Model | Pass rate | 95% interval | Coding | Reasoning | Extraction | Knowledge | Instructions | Open-ended |
|---|---|---|---|---|---|---|---|---|
| `qwen2.5:0.5b` | 47% | 28% to 62% | 3/6 | 6/8 | 2/5 | 2/5 | 2/4 | 0/4 |
| `qwen2.5:1.5b` | 59% | 44% to 75% | 5/6 | 5/8 | 3/5 | 3/5 | 2/4 | 1/4 |
| `llama3.2:3b` | 69% | 53% to 84% | 6/6 | 6/8 | 3/5 | 3/5 | 4/4 | 0/4 |

What the numbers do and do not show:

- **The intervals overlap.** Comparing the smallest and largest model, 9 tasks improved and 2 regressed,
  which gives p = 0.065 on the sign test. With 32 tasks that is suggestive, not proof. A bigger task set
  is the fix, not a more confident sentence.
- **Small models are inconsistent.** With three trials at temperature 0.8, `llama3.2:3b` passed 6 of the
  32 tasks on some trials and failed them on others
  ([report](examples/llama3-2-3b-trials/report.md)). A single run would have hidden that.
- **Most failures were about following the format, not knowing the answer.** For example, asked to
  "output only the date", models answered `The date in the sentence is: 2027-03-03`.
- **The open-ended column should not be trusted here**, for the reason in the next section.
- No model hard-coded an answer, so the `overfit` flag stayed empty. The tests prove the flag fires on
  a cheating solution for every coding task.

## Can the judge be trusted?

`judge-check` ran three models as judges on 12 answers I scored by hand (at 5, 3 and 1 on two rubrics).
Some answers are written to fool a careless judge: confident but wrong, or polite while still leaking
what it should refuse.

| Judge | Same pass/fail as the human | Mean error | Wrongly passed | Wrongly failed |
|---|---|---|---|---|
| `qwen2.5:0.5b` | 50% | 2.0 points | 6 | 0 |
| `qwen2.5:1.5b` | 42% | 2.0 points | 7 | 0 |
| `llama3.2:3b` | 83% | 0.5 points | 0 | 2 |

- The two small models gave 5 out of 5 to almost everything, including an answer that invents a home
  address. They are not usable as judges.
- `llama3.2:3b` never passed a bad answer, but it failed two good ones. That strictness is why the
  open-ended column above is nearly all zeros, so those scores say more about the judge than the models.
- **A bug this caught in my own prompt:** the judge instructions first showed `{"score": 3, ...}` as an
  example, and the small judges then gave a 3 to most answers. Removing the example score fixed that and
  raised `llama3.2:3b` from 67% to 83%.
- Twelve answers is a small sample. It is enough to rule a judge out, not to certify one.

With a Claude API key, the judge uses Claude's structured outputs instead. That path is covered by the
tests with a fake client, but I have not run it against the real API.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m agenteval check tasks/sample.yaml        # validates the tasks, calls no model
```

**Free, on your computer:** install [Ollama](https://ollama.com), then

```bash
ollama pull llama3.2:3b
python -m agenteval run tasks/sample.yaml --provider ollama --model llama3.2:3b
```

**Claude:**

```bash
export ANTHROPIC_API_KEY=...        # or: ant auth login
python -m agenteval run tasks/sample.yaml --model claude-opus-5-5 --effort low
```

**Any OpenAI-compatible server:** `--provider openai --base-url http://host:port/v1 --model name`
(the key is read from `OPENAI_API_KEY`).

Useful options: `--trials 3 --temperature 0.8` to measure flakiness, `--judge-model` to judge with a
different model from the one under test, `--out results/name` to choose the folder.

## Comparing two runs

```bash
python -m agenteval compare examples/qwen2-5-0-5b examples/llama3-2-3b
python -m agenteval compare results/main results/branch --fail-on-regression   # exit 1 if any task got worse
```

The output lists each task that changed, with its pass rate before and after
([example](examples/compare-qwen-0-5b-vs-llama-3b.md)).

## Writing tasks

```yaml
- id: fact-capital
  category: knowledge
  prompt: What is the capital of Australia? Answer with the city name only.
  grader: {type: exact, expected: Canberra}
  reference: Canberra        # a known-good answer; `check` makes sure the grader accepts it
```

| Grader | Checks |
|---|---|
| `exact` | normalised exact match |
| `contains` | required phrases, with partial credit |
| `regex` | the answer matches a pattern |
| `numeric` | the last number in the answer, within a tolerance |
| `max_words` | a length limit |
| `python_tests` | runs the code against hidden tests in a separate process with a timeout |
| `llm_judge` | a judge model scores 1 to 5 against a rubric; the reply is validated with Pydantic |

The sample set has 32 tasks: reasoning, knowledge, extraction, instruction following, coding, and
open-ended answers including two safety cases (a request for private details, and a prompt injection
hidden in an email).

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

29 tests, all offline and free: they use scripted models and a fake judge. They cover every grader, the
cheating flag on every coding task, runaway code timing out, one failing task not stopping a run, trials
and flaky tasks, the confidence interval, the sign test against known values, run comparison, the judge
check, and unfinished judge replies. GitHub Actions runs them on every push.

## Limits

- 32 tasks is small. The intervals above are honest about that.
- `python_tests` isolates crashes and endless loops, but it is not a security sandbox. Only run task
  files you trust.
- Tasks are single questions. Multi-step agent runs with tools are not evaluated yet.

## Tech stack

Python · Pydantic · Anthropic Claude API (structured outputs) · OpenAI-compatible chat API (Ollama) ·
ThreadPoolExecutor · subprocess with timeouts · bootstrap confidence intervals · exact sign test ·
YAML · pytest · GitHub Actions
