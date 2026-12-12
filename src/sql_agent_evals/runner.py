"""Run the agent over the golden set and score every answer.

Results go to results/<name>/results.jsonl, one line per case, written as each case
finishes. A run is resumable: start it again with the same --name and finished cases are
skipped. That matters on the Groq free tier, where a full run takes days of budget, and
llm-gateway's cache replays any model call already made, for free.
"""

import json
from collections.abc import Callable, Iterable
from contextlib import nullcontext
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sql_agent_evals.agent import Agent
from sql_agent_evals.cases import SMOKE_TAG, Case
from sql_agent_evals.gold import Connection
from sql_agent_evals.judge import Judge
from sql_agent_evals.report import golden_fingerprint, read_records
from sql_agent_evals.score import load_gold, score_case


def select_cases(cases: list[Case], *, smoke: bool = False, ids: Iterable[str] = ()) -> list[Case]:
    wanted = set(ids)
    if wanted:
        unknown = wanted - {c.id for c in cases}
        if unknown:
            raise ValueError(f"unknown case ids: {', '.join(sorted(unknown))}")
        return [c for c in cases if c.id in wanted]
    return [c for c in cases if SMOKE_TAG in c.tags] if smoke else cases


def new_run_name() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S")


def run_eval(
    cases: list[Case],
    *,
    agent: Agent,
    conn: Connection | None,
    data_dir: Path,
    run_dir: Path,
    meta: dict[str, Any],
    judge: Judge | None = None,
    log: Callable[[str], None] = print,
) -> list[dict[str, Any]]:
    run_dir.mkdir(parents=True, exist_ok=True)
    results_path = run_dir / "results.jsonl"
    meta_path = run_dir / "run.json"
    fingerprint = golden_fingerprint(data_dir)
    if meta_path.exists():
        previous = json.loads(meta_path.read_text(encoding="utf-8"))
        if previous.get("golden_fingerprint") != fingerprint:
            raise ValueError(f"{run_dir} was started on another golden set; use a new --name")
        meta = previous | {k: v for k, v in meta.items() if k == "case_ids"}
    else:
        meta = meta | {
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "golden_fingerprint": fingerprint,
        }
    meta["case_ids"] = sorted(set(meta.get("case_ids", [])) | {c.id for c in cases})
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    done = {r["id"] for r in read_records(results_path)}
    todo = [c for c in cases if c.id not in done]
    if done:
        log(f"resuming {run_dir.name}: {len(done)} cases done, {len(todo)} to go")

    records = []
    with results_path.open("a", encoding="utf-8") as out:
        for i, case in enumerate(todo, 1):
            answer = agent.ask(case.question)
            gold = load_gold(data_dir, case) if case.expected_status == "answered" else None
            score = score_case(case, answer, gold=gold, conn=conn)
            verdict = None
            if judge is not None and score.status_ok and answer.status != "error":
                trace_id = f"evals-{meta['name']}-{case.id}"
                verdict = judge.grade(case, answer, gold, trace_id=trace_id).to_dict()
            record = {
                "id": case.id,
                "question": case.question,
                "answer": asdict(answer),
                "score": score.to_dict(),
                "judge": verdict,
            }
            out.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            out.flush()
            records.append(record)
            mark = "PASS" if score.passed else "FAIL"
            judged = f" | judge {verdict['verdict']}" if verdict else ""
            log(f"[{i}/{len(todo)}] {case.id} {mark} {score.reason}{judged}")
    return records


def connect(database_url: str):
    """The agent's read-only role: the agent's SQL is re-run with its own permissions."""
    if not database_url:
        return nullcontext(None)
    import psycopg

    return psycopg.connect(database_url, connect_timeout=10, autocommit=True)
