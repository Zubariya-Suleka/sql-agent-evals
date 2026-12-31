from fakes import FakeConnection

from sql_agent_evals.agent import AgentAnswer
from sql_agent_evals.cases import Case
from sql_agent_evals.score import score_case

ANSWERED = Case(
    id="q999",
    question="How many orders have the status canceled?",
    expected_status="answered",
    gold_sql="SELECT count(*) FROM orders WHERE order_status = 'canceled'",
    check_sql="SELECT 1",
    tags=["single_table", "smoke"],
    difficulty="easy",
)
AMBIGUOUS = Case(
    id="q998",
    question="Who is the best seller overall?",
    expected_status="needs_clarification",
    tags=["ambiguous"],
    difficulty="easy",
)
GOLD = {"ordered": False, "rows": [[625]], "columns": ["count"]}


def answered(sql: str) -> AgentAnswer:
    return AgentAnswer(status="answered", sql=sql, answer="625")


def test_matching_rows_pass():
    conn = FakeConnection({"SELECT 625": [(625,)]})
    score = score_case(ANSWERED, answered("SELECT 625"), gold=GOLD, conn=conn)
    assert score.passed and score.execution_match and score.status_ok
    assert score.smoke and score.bucket == "single_table"


def test_within_tolerance_still_passes():
    conn = FakeConnection({"SELECT 627": [(627.0,)]})  # 0.3% off
    assert score_case(ANSWERED, answered("SELECT 627"), gold=GOLD, conn=conn).passed


def test_wrong_rows_fail():
    conn = FakeConnection({"SELECT 700": [(700,)]})
    score = score_case(ANSWERED, answered("SELECT 700"), gold=GOLD, conn=conn)
    assert not score.passed and score.execution_match is False
    assert score.reason == "values differ"


def test_sql_that_fails_when_rerun_fails_the_case():
    score = score_case(ANSWERED, answered("SELECT * FROM nope"), gold=GOLD, conn=FakeConnection())
    assert not score.passed
    assert score.reason.startswith('sql failed: relation "nope" does not exist')


def test_wrong_status_fails_without_running_sql():
    conn = FakeConnection()
    answer = AgentAnswer(status="cannot_answer", explanation="no data")
    score = score_case(ANSWERED, answer, gold=GOLD, conn=conn)
    assert not score.passed and not score.status_ok
    assert conn.queries == []


def test_agent_error_fails():
    answer = AgentAnswer(status="error", error="no answer after 8 model calls")
    score = score_case(ANSWERED, answer, gold=GOLD, conn=FakeConnection())
    assert score.reason == "agent error: no answer after 8 model calls"


def test_declining_an_ambiguous_question_passes():
    answer = AgentAnswer(status="needs_clarification", explanation="best by what?")
    score = score_case(AMBIGUOUS, answer, gold=None, conn=None)
    assert score.passed and score.execution_match is None


def test_answering_an_ambiguous_question_fails():
    score = score_case(AMBIGUOUS, answered("SELECT 1"), gold=None, conn=None)
    assert not score.passed
    assert score.reason == "status answered, expected needs_clarification"
