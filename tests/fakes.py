"""Stand-ins for the database and the agent, so the pipeline runs without either."""

import json
from pathlib import Path
from typing import Any

from sql_agent_evals.agent import AgentAnswer
from sql_agent_evals.cases import Case

DATA = Path(__file__).resolve().parent.parent / "data"


class FakeCursor:
    def __init__(self, columns: list[str], rows: list[tuple]) -> None:
        self.description = [type("Col", (), {"name": c})() for c in columns]
        self._rows = rows

    def fetchall(self) -> list[tuple]:
        return self._rows


class FakeConnection:
    """Returns canned rows per SQL string; anything unknown raises like a SQL error."""

    def __init__(self, results: dict[str, list[tuple]] | None = None) -> None:
        self.results = results or {}
        self.queries: list[str] = []

    def execute(self, query: str) -> Any:
        self.queries.append(query)
        if query not in self.results:
            raise RuntimeError(f'relation "nope" does not exist\nLINE 1: {query}')
        rows = self.results[query]
        return FakeCursor([f"c{i}" for i in range(len(rows[0]) if rows else 1)], rows)


def gold_rows(case_id: str) -> list[tuple]:
    gold = json.loads((DATA / "gold_results" / f"{case_id}.json").read_text("utf-8"))
    return [tuple(r) for r in gold["rows"]]


class PerfectAgent:
    """Answers every case the way the golden set expects (its SQL is the gold SQL)."""

    def __init__(self, cases: list[Case], *, wrong: set[str] = frozenset()) -> None:
        self.by_question = {c.question: c for c in cases}
        self.wrong = wrong
        self.asked: list[str] = []

    def ask(self, question: str) -> AgentAnswer:
        case = self.by_question[question]
        self.asked.append(case.id)
        if case.id in self.wrong:
            return AgentAnswer(status="answered", sql="SELECT 1", answer="1", explanation="x")
        if case.expected_status != "answered":
            return AgentAnswer(status=case.expected_status, explanation="unclear what best means")
        return AgentAnswer(
            status="answered",
            sql=case.gold_sql,
            answer="the answer",
            explanation="counts rows",
            steps=4,
            usage={"prompt": 1000, "completion": 100, "cached": 200, "gateway_cache_hits": 0},
        )
