"""python -m agenteval run tasks/sample.yaml [--model M] [--judge-model J] [--out results/run1]"""
import argparse
from datetime import datetime
from pathlib import Path

from .report import save, summarize
from .runner import run_eval
from .tasks import load_tasks


def main() -> None:
    parser = argparse.ArgumentParser(prog="agenteval", description="Evaluate an LLM on graded tasks")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run a task file against a model")
    run.add_argument("tasks", type=Path)
    run.add_argument("--model", default="claude-opus-5-5")
    run.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    run.add_argument("--judge-model", default="claude-opus-5-5")
    run.add_argument("--workers", type=int, default=4)
    run.add_argument("--out", type=Path, default=None)
    check = sub.add_parser("check", help="validate a task file without calling any model")
    check.add_argument("tasks", type=Path)
    args = parser.parse_args()

    tasks = load_tasks(args.tasks)
    if args.command == "check":
        print(f"{len(tasks)} valid tasks in {args.tasks}")
        return

    import anthropic
    from .models import ClaudeModel
    client = anthropic.Anthropic()
    model = ClaudeModel(args.model, effort=args.effort, client=client)
    needs_judge = any(t.grader["type"] == "llm_judge" for t in tasks)
    results = run_eval(tasks, model, client if needs_judge else None, args.judge_model, workers=args.workers)
    if results and all(r.error and "authentication" in r.error for r in results):
        raise SystemExit("No Claude API credentials found. Run `ant auth login`, or set ANTHROPIC_API_KEY.")
    summary = summarize(results)
    out = args.out or Path("results") / datetime.now().strftime("%Y%m%d-%H%M%S")
    report = save(results, summary, args.model, out)
    print(f"Pass rate {summary['passed']}/{summary['tasks']} ({summary['pass_rate']:.0%}); report: {report}")


if __name__ == "__main__":
    main()
