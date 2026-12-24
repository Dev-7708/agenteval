"""python -m agenteval run tasks/sample.yaml [--provider ollama --model qwen2.5:1.5b] [--out results/run1]"""
import argparse
from datetime import datetime
from pathlib import Path

from .compare import compare, load_run
from .compare import to_markdown as compare_markdown
from .judge_check import check_judge, load_labelled
from .judge_check import to_markdown as judge_markdown
from .judge import ClaudeJudge, ModelJudge
from .models import PROVIDERS, make_model
from .report import save, summarize
from .runner import run_eval
from .tasks import load_tasks, verify_references

HELP = {
    "claude": "Check your Claude API credentials: run `ant auth login`, or set ANTHROPIC_API_KEY.",
    "ollama": "Check that Ollama is running (`ollama serve`) and the model is downloaded (`ollama pull <model>`).",
    "openai": "Check --base-url, --model and OPENAI_API_KEY.",
}


def make_judge(provider: str, model: str, base_url: str | None):
    if provider == "claude":
        import anthropic
        return ClaudeJudge(anthropic.Anthropic(), model)
    return ModelJudge(make_model(provider, model, base_url=base_url))


def main() -> None:
    parser = argparse.ArgumentParser(prog="agenteval", description="Evaluate an LLM on graded tasks")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run a task file against a model")
    run.add_argument("tasks", type=Path)
    run.add_argument("--provider", default="claude", choices=PROVIDERS,
                     help="claude (API key), ollama (local and free) or openai (any compatible server)")
    run.add_argument("--model", default=None, help="default: claude-opus-5-5 for claude")
    run.add_argument("--base-url", default=None, help="server address for ollama or openai providers")
    run.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"],
                     help="Claude only")
    run.add_argument("--judge-provider", default=None, choices=PROVIDERS, help="default: same as --provider")
    run.add_argument("--judge-model", default=None, help="default: same as --model")
    run.add_argument("--trials", type=int, default=1, help="run every task this many times to measure flakiness")
    run.add_argument("--temperature", type=float, default=0.0, help="ollama and openai providers; raise it with --trials")
    run.add_argument("--workers", type=int, default=4)
    run.add_argument("--out", type=Path, default=None)
    check = sub.add_parser("check", help="validate a task file without calling any model")
    check.add_argument("tasks", type=Path)
    diff = sub.add_parser("compare", help="compare two saved runs task by task")
    diff.add_argument("base", type=Path, help="folder of the earlier run")
    diff.add_argument("new", type=Path, help="folder of the later run")
    diff.add_argument("--fail-on-regression", action="store_true",
                      help="exit with status 1 if any task got worse, for use in CI")
    jc = sub.add_parser("judge-check", help="score hand-labelled answers to see how far a judge can be trusted")
    jc.add_argument("labelled", type=Path, help="for example tasks/judge_labelled.yaml")
    jc.add_argument("--provider", default="claude", choices=PROVIDERS)
    jc.add_argument("--model", default=None)
    jc.add_argument("--base-url", default=None)
    args = parser.parse_args()

    if args.command == "judge-check":
        if args.provider != "claude" and not args.model:
            parser.error("--model is required with this provider")
        judge = make_judge(args.provider, args.model or "claude-opus-5-5", args.base_url)
        report = check_judge(load_labelled(args.labelled), judge)
        if report["scored"] == 0:
            raise SystemExit(f"The judge gave no usable verdict. First problem: {report['rows'][0]['note']}\n{HELP[args.provider]}")
        print(judge_markdown(report, judge.name))
        return

    if args.command == "compare":
        base, new = load_run(args.base), load_run(args.new)
        result = compare(base, new)
        print(compare_markdown(result, base, new))
        if args.fail_on_regression and result["regressed"]:
            raise SystemExit(1)
        return

    tasks = load_tasks(args.tasks)
    if args.command == "check":
        checked, problems = verify_references(tasks)
        print(f"{len(tasks)} valid tasks in {args.tasks}; "
              f"{checked - len(problems)}/{checked} reference answers pass their own graders")
        if problems:
            raise SystemExit("\n".join(problems))
        return

    if args.provider != "claude" and not args.model:
        parser.error("--model is required with this provider, for example --model qwen2.5:1.5b")
    args.model = args.model or "claude-opus-5-5"
    try:
        model = make_model(args.provider, args.model, args.effort, args.base_url, args.temperature)
        judge = None
        if any(t.grader["type"] == "llm_judge" for t in tasks):
            judge = make_judge(args.judge_provider or args.provider, args.judge_model or args.model, args.base_url)
    except ValueError as exc:
        parser.error(str(exc))
    results = run_eval(tasks, model, judge, workers=args.workers, trials=args.trials)
    if results and all(r.error for r in results):
        raise SystemExit(f"Every task failed, so nothing was measured. First error: {results[0].error}\n{HELP[args.provider]}")
    summary = summarize(results)
    out = args.out or Path("results") / datetime.now().strftime("%Y%m%d-%H%M%S")
    report = save(results, summary, args.model, out)
    low, high = summary["pass_rate_ci95"]
    print(f"Pass rate {summary['pass_rate']:.0%} (95% interval {low:.0%} to {high:.0%}) "
          f"on {summary['tasks']} tasks x {summary['trials']} trial(s); report: {report}")

if __name__ == "__main__":
    main()
