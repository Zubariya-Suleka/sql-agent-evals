import json

import httpx

from sql_agent_evals.agent import AgentAnswer
from sql_agent_evals.cases import Case
from sql_agent_evals.judge import Judge, judge_prompt, parse_verdict

CASE = Case(
    id="q999",
    question="How many orders have the status canceled?",
    expected_status="answered",
    gold_sql="SELECT 1",
    check_sql="SELECT 1",
    tags=["single_table"],
    difficulty="easy",
)
GOLD = {"columns": ["count"], "rows": [[625]]}
ANSWER = AgentAnswer(status="answered", sql="SELECT 625", answer="625", explanation="counts")


def test_parse_verdict():
    assert parse_verdict('{"verdict": "PASS", "reason": "agrees"}').verdict == "pass"
    assert parse_verdict('{"verdict": "fail", "reason": "says 600"}').reason == "says 600"
    assert parse_verdict("not json").verdict == "error"
    assert parse_verdict('{"verdict": "maybe"}').verdict == "error"


def test_prompt_shows_the_correct_rows_for_answered_cases():
    prompt = judge_prompt(CASE, ANSWER, GOLD)
    assert "Correct result rows: [[625]]" in prompt
    assert "Agent answer: 625" in prompt


def test_prompt_shows_the_note_for_declined_cases():
    case = CASE.model_copy(update={"expected_status": "cannot_answer", "notes": "no cost data"})
    answer = AgentAnswer(status="cannot_answer", explanation="costs are not in the data")
    prompt = judge_prompt(case, answer, None)
    assert "Grader's note: no cost data" in prompt
    assert "Correct result rows" not in prompt


def test_grade_calls_the_gateway_cacheably():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["trace"] = request.headers["x-trace-id"]
        seen["project"] = request.headers["x-project"]
        content = json.dumps({"verdict": "pass", "reason": "states 625"})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    judge = Judge(
        "http://gw/v1", "groq/openai/gpt-oss-120b", transport=httpx.MockTransport(handler)
    )
    verdict = judge.grade(CASE, ANSWER, GOLD, trace_id="evals-smoke-q999")
    assert verdict.verdict == "pass"
    assert seen["body"]["temperature"] == 0  # cached by the gateway on re-runs
    assert seen["body"]["model"] == "groq/openai/gpt-oss-120b"
    assert (seen["trace"], seen["project"]) == ("evals-smoke-q999", "sql-agent-evals")


def test_gateway_failure_is_an_error_verdict_not_a_crash():
    transport = httpx.MockTransport(lambda r: httpx.Response(429, json={"error": {}}))
    judge = Judge("http://gw/v1", "m", transport=transport)
    assert judge.grade(CASE, ANSWER, GOLD, trace_id="t").verdict == "error"
