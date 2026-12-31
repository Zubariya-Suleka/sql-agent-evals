import json

import pytest
from fakes import DATA, FakeConnection, PerfectAgent, gold_rows

from sql_agent_evals.cases import load_cases
from sql_agent_evals.report import write_report
from sql_agent_evals.runner import run_eval, select_cases

CASES = load_cases(DATA / "golden.jsonl")
SMOKE = select_cases(CASES, smoke=True)


def gold_connection(cases) -> FakeConnection:
    return FakeConnection({c.gold_sql: gold_rows(c.id) for c in cases if c.gold_sql})


def run(tmp_path, agent, cases=SMOKE, name="smoke"):
    return run_eval(
        cases,
        agent=agent,
        conn=gold_connection(cases),
        data_dir=DATA,
        run_dir=tmp_path / name,
        meta={"name": name, "subset": "smoke", "agent_model": None, "judge_model": None},
        log=lambda _: None,
    )


def test_select_cases():
    assert len(SMOKE) == 10
    assert [c.id for c in select_cases(CASES, ids=["q002", "q001"])] == ["q001", "q002"]
    with pytest.raises(ValueError, match="q999"):
        select_cases(CASES, ids=["q999"])


def test_a_perfect_agent_passes_every_smoke_case(tmp_path):
    records = run(tmp_path, PerfectAgent(CASES))
    assert len(records) == 10
    assert all(r["score"]["passed"] for r in records), [r["score"] for r in records]
    summary = write_report(tmp_path / "smoke")
    assert summary["pass_rate"] == 1.0
    assert summary["execution_accuracy"] == 1.0
    assert summary["decline_accuracy"] == 1.0
    assert (tmp_path / "smoke" / "report.html").read_text().count("<tr class='pass'>") == 10


def test_every_gold_query_scores_as_correct_against_itself(tmp_path):
    # The whole golden set through the scorer: proves compare.py and the stored results
    # agree for all 85 answered cases (a broken gold file would fail here).
    records = run(tmp_path, PerfectAgent(CASES), cases=CASES, name="full")
    failing = [r["score"] for r in records if not r["score"]["passed"]]
    assert failing == []


def test_a_wrong_answer_is_scored_and_reported(tmp_path):
    wrong = next(c.id for c in SMOKE if c.expected_status == "answered")
    records = run(tmp_path, PerfectAgent(CASES, wrong={wrong}))
    failed = [r for r in records if not r["score"]["passed"]]
    assert [r["id"] for r in failed] == [wrong]
    summary = write_report(tmp_path / "smoke")
    assert summary["passed"] == 9
    assert summary["case_passed"][wrong] is False


def test_a_run_resumes_where_it_stopped(tmp_path):
    first = PerfectAgent(CASES)
    run(tmp_path, first, cases=SMOKE[:4])
    second = PerfectAgent(CASES)
    run(tmp_path, second, cases=SMOKE)
    assert second.asked == [c.id for c in SMOKE[4:]]
    lines = (tmp_path / "smoke" / "results.jsonl").read_text().splitlines()
    assert sorted(json.loads(line)["id"] for line in lines) == sorted(c.id for c in SMOKE)
    meta = json.loads((tmp_path / "smoke" / "run.json").read_text())
    assert meta["case_ids"] == sorted(c.id for c in SMOKE)


def test_resuming_on_a_changed_golden_set_is_refused(tmp_path):
    run(tmp_path, PerfectAgent(CASES), cases=SMOKE[:1])
    meta_path = tmp_path / "smoke" / "run.json"
    meta = json.loads(meta_path.read_text()) | {"golden_fingerprint": "older"}
    meta_path.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="another golden set"):
        run(tmp_path, PerfectAgent(CASES))
