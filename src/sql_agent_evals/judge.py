"""An LLM judge for what execution accuracy can't see: the words around the SQL.

Execution accuracy says whether the agent's query returns the gold rows. It doesn't say
whether the short answer reports those rows correctly, or whether a refusal names the
real gap. The judge checks only that, and its verdict is reported next to the score,
never folded into pass/fail: a judge is a model too, and can be wrong.

It runs through llm-gateway at temperature 0, so a re-run is served from the gateway
cache and costs nothing. Use a different model from the agent's, so it isn't grading
its own writing.
"""

import json
from dataclasses import asdict, dataclass
from typing import Any

import httpx

from sql_agent_evals.agent import AgentAnswer
from sql_agent_evals.cases import Case

MAX_GOLD_ROWS_SHOWN = 20

SYSTEM_PROMPT = """\
You grade answers from a SQL agent over an e-commerce database. Reply with JSON only: \
{"verdict": "pass" or "fail", "reason": "<one sentence>"}.

For an answered question you get the question, the agent's SQL, its short answer, its \
explanation and the correct result rows. Pass only if the short answer states values \
that agree with the correct rows (rounding is fine) and the explanation describes what \
the SQL actually does. Do not judge the SQL itself; that is checked elsewhere.

For a question the agent declined (needs_clarification or cannot_answer), pass only if \
its explanation names the actual ambiguity or the missing data, as described in the \
grader's note."""


@dataclass
class Verdict:
    verdict: str  # pass | fail | error
    reason: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def judge_prompt(case: Case, answer: AgentAnswer, gold: dict[str, Any] | None) -> str:
    parts = [f"Question: {case.question}", f"Agent status: {answer.status}"]
    if answer.status == "answered":
        rows = (gold or {}).get("rows", [])
        shown = json.dumps(rows[:MAX_GOLD_ROWS_SHOWN], ensure_ascii=False)
        more = (
            f" (first {MAX_GOLD_ROWS_SHOWN} of {len(rows)})"
            if len(rows) > MAX_GOLD_ROWS_SHOWN
            else ""
        )
        parts += [
            f"Agent SQL: {answer.sql}",
            f"Agent answer: {answer.answer}",
            f"Agent explanation: {answer.explanation}",
            f"Correct result columns: {json.dumps((gold or {}).get('columns', []))}",
            f"Correct result rows{more}: {shown}",
        ]
    else:
        parts += [
            f"Agent explanation: {answer.explanation or answer.answer}",
            f"Grader's note: {case.notes or 'none'}",
        ]
    return "\n".join(parts)


def parse_verdict(text: str) -> Verdict:
    try:
        data = json.loads(text)
        verdict = str(data["verdict"]).strip().lower()
        if verdict not in ("pass", "fail"):
            raise ValueError(verdict)
        return Verdict(verdict, str(data.get("reason", "")).strip())
    except (ValueError, KeyError, TypeError):
        return Verdict("error", f"unreadable judge reply: {text[:200]}")


class Judge:
    def __init__(
        self,
        gateway_url: str,
        model: str,
        *,
        timeout_s: float = 300.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self._client = httpx.Client(
            base_url=gateway_url,
            timeout=timeout_s,
            headers={"X-Project": "sql-agent-evals"},
            transport=transport,
        )

    def grade(
        self, case: Case, answer: AgentAnswer, gold: dict[str, Any] | None, *, trace_id: str
    ) -> Verdict:
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "max_completion_tokens": 1024,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": judge_prompt(case, answer, gold)},
            ],
        }
        try:
            response = self._client.post(
                "chat/completions", json=payload, headers={"X-Trace-Id": trace_id}
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"] or ""
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            return Verdict("error", f"judge call failed: {exc}"[:300])
        return parse_verdict(content)

    def close(self) -> None:
        self._client.close()
