"""Scoring one answer against its case.

A case passes when the agent chose the expected status and, for an answered case, its SQL
returns the gold result (compare.py's rules). The SQL is re-run here as the agent's
read-only role, so the score depends on what the query returns, not on the answer text.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from sql_agent_evals.agent import AgentAnswer
from sql_agent_evals.cases import Case
from sql_agent_evals.compare import compare_results
from sql_agent_evals.gold import Connection, run_query, sql_fingerprint


@dataclass
class CaseScore:
    id: str
    bucket: str
    difficulty: str
    smoke: bool
    expected_status: str
    status: str
    status_ok: bool
    execution_match: bool | None  # None: not an answered case, or not reached
    passed: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class StaleGold(Exception):
    """A gold result was built from an older gold_sql: rebuild before scoring."""


def load_gold(data_dir: Path, case: Case) -> dict[str, Any]:
    gold = json.loads((data_dir / "gold_results" / f"{case.id}.json").read_text("utf-8"))
    if gold["gold_sql_fingerprint"] != sql_fingerprint(case.gold_sql or ""):
        raise StaleGold(f"{case.id}: gold result is stale; run `just build-gold {case.id}`")
    return gold


def ordered(case: Case, gold: dict[str, Any]) -> bool:
    return case.order_matters if case.order_matters is not None else bool(gold["ordered"])


def score_case(
    case: Case,
    answer: AgentAnswer,
    *,
    gold: dict[str, Any] | None,
    conn: Connection | None,
) -> CaseScore:
    base = {
        "id": case.id,
        "bucket": case.bucket,
        "difficulty": case.difficulty,
        "smoke": "smoke" in case.tags,
        "expected_status": case.expected_status,
        "status": answer.status,
    }
    status_ok = answer.status == case.expected_status

    def result(passed: bool, reason: str, match: bool | None = None) -> CaseScore:
        return CaseScore(
            **base, status_ok=status_ok, execution_match=match, passed=passed, reason=reason
        )

    if answer.status == "error":
        return result(False, f"agent error: {answer.error or 'unknown'}")
    if not status_ok:
        return result(False, f"status {answer.status}, expected {case.expected_status}")
    if case.expected_status != "answered":
        return result(True, f"correctly {answer.status}")
    if gold is None or conn is None:
        raise ValueError(f"{case.id}: answered cases need the gold result and a connection")
    try:
        actual = run_query(conn, answer.sql)
    except Exception as exc:  # the agent's SQL failed when re-run
        first_line = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
        return result(False, f"sql failed: {first_line[:300]}", False)
    comparison = compare_results(gold["rows"], actual.rows, ordered=ordered(case, gold))
    return result(comparison.match, comparison.reason, comparison.match)
