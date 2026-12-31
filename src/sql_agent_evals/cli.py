"""`sql-agent-evals` command line.

    uv run sql-agent-evals run --smoke             # 10 cases, one per bucket and more
    uv run sql-agent-evals run --name full         # all 100; re-run the same line to resume
    uv run sql-agent-evals report results/full     # rebuild summary.json and report.html
    uv run sql-agent-evals gate results/full/summary.json --baseline baselines/smoke.json

`run` needs the Olist Postgres, llm-gateway and a sql-agent checkout (SQL_AGENT_DIR).
`gate --check-baseline` needs none of them, which is what CI runs.
"""

import argparse
import json
import sys
from pathlib import Path

from sql_agent_evals.agent import SqlAgentCli
from sql_agent_evals.cases import load_cases
from sql_agent_evals.config import get_settings
from sql_agent_evals.gate import check, load_gate_config
from sql_agent_evals.judge import Judge
from sql_agent_evals.report import golden_fingerprint, write_report
from sql_agent_evals.runner import connect, new_run_name, run_eval, select_cases


def _run(args: argparse.Namespace) -> None:
    settings = get_settings()
    cases = select_cases(
        load_cases(settings.data_dir / "golden.jsonl"), smoke=args.smoke, ids=args.ids
    )
    name = args.name or new_run_name()
    run_dir = settings.results_dir / name
    agent_dir = settings.sql_agent_dir.resolve()
    if not (agent_dir / "pyproject.toml").exists():
        sys.exit(f"no sql-agent checkout at {agent_dir}; set SQL_AGENT_DIR")
    model = args.model or settings.agent_model
    judge = (
        Judge(settings.gateway_url, args.judge_model or settings.judge_model)
        if args.judge
        else None
    )
    meta = {
        "name": name,
        "subset": "ids" if args.ids else "smoke" if args.smoke else "full",
        "agent_model": model,
        "judge_model": judge.model if judge else None,
    }
    try:
        conn_context = connect(settings.database_url.get_secret_value())
    except Exception as exc:
        sys.exit(f"cannot reach the Olist Postgres ({exc}); in sql-agent: just db up")
    try:
        with conn_context as conn:
            run_eval(
                cases,
                agent=SqlAgentCli(agent_dir, model=model),
                conn=conn,
                data_dir=settings.data_dir,
                run_dir=run_dir,
                meta=meta,
                judge=judge,
            )
    finally:
        if judge:
            judge.close()
    summary = write_report(run_dir)
    print(
        f"\n{summary['passed']}/{summary['cases']} passed ({summary['pass_rate']:.0%}) · "
        f"report: {run_dir / 'report.html'}"
    )


def _report(args: argparse.Namespace) -> None:
    summary = write_report(args.run_dir)
    print(json.dumps({k: summary[k] for k in ("cases", "passed", "pass_rate")}))


def _gate(args: argparse.Namespace) -> None:
    settings = get_settings()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    baseline = None
    if args.baseline and not args.check_baseline:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    result = check(
        summary,
        config=load_gate_config(args.config),
        baseline=baseline,
        golden_fingerprint=golden_fingerprint(settings.data_dir),
    )
    for note in result.notes:
        print(f"  {note}")
    for failure in result.failures:
        print(f"FAIL {failure}")
    print("gate passed" if result.ok else "gate failed")
    sys.exit(0 if result.ok else 1)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="sql-agent-evals")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="ask the agent every selected case and score it")
    run.add_argument("--smoke", action="store_true", help="only the 10 smoke cases")
    run.add_argument("--ids", nargs="+", default=[], help="only these case ids")
    run.add_argument("--name", help="run name (default: a timestamp); reuse it to resume")
    run.add_argument("--model", help="agent model, e.g. groq/qwen/qwen3.8-27b")
    run.add_argument("--judge", action="store_true", help="also grade answer text with an LLM")
    run.add_argument("--judge-model", help="judge model (default: JUDGE_MODEL)")
    run.set_defaults(func=_run)

    report = sub.add_parser("report", help="rebuild summary.json and report.html for a run")
    report.add_argument("run_dir", type=Path)
    report.set_defaults(func=_report)

    gate = sub.add_parser("gate", help="fail if a run is below the floors or the baseline")
    gate.add_argument("summary", type=Path, help="a run's summary.json, or a baseline file")
    gate.add_argument("--baseline", type=Path, help="committed baseline summary to compare with")
    gate.add_argument(
        "--check-baseline",
        action="store_true",
        help="check a committed baseline alone: same golden set, floors met (CI)",
    )
    gate.add_argument("--config", type=Path, default=Path("gate.toml"))
    gate.set_defaults(func=_gate)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
