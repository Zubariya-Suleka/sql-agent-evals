import json
import subprocess
from pathlib import Path

from sql_agent_evals.agent import AgentAnswer, SqlAgentCli

CLI_JSON = {
    "run_id": "20261212T101500-a1b2c3",
    "status": "answered",
    "final": {
        "status": "answered",
        "sql": "SELECT count(*) FROM orders",
        "answer": "99441",
        "explanation": "counts orders",
    },
    "error": None,
    "steps": 4,
    "usage": {"prompt": 3000, "completion": 200, "cached": 1000, "gateway_cache_hits": 1},
    "seconds": 12.5,
    "trace": "runs/20261212T101500-a1b2c3.jsonl",
}


def test_command_runs_the_agent_cli_in_its_checkout():
    cli = SqlAgentCli(Path("/work/sql-agent"), model="groq/qwen/qwen3.8-27b")
    assert cli.command("How many orders?") == [
        "uv", "run", "--directory", "/work/sql-agent", "sql-agent", "ask", "How many orders?",
        "--model", "groq/qwen/qwen3.8-27b", "--json",
    ]  # fmt: skip


def test_reads_the_cli_json(monkeypatch):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(CLI_JSON), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    answer = SqlAgentCli(Path(".")).ask("How many orders?")
    assert answer.status == "answered"
    assert answer.sql == "SELECT count(*) FROM orders"
    assert answer.run_id == "20261212T101500-a1b2c3"
    assert answer.usage["cached"] == 1000


def test_an_errored_run_still_has_its_json(monkeypatch):
    errored = CLI_JSON | {"status": "error", "final": None, "error": "no answer after 8 calls"}

    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout=json.dumps(errored), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    answer = SqlAgentCli(Path(".")).ask("q")
    assert (answer.status, answer.error, answer.sql) == ("error", "no answer after 8 calls", "")


def test_a_crash_becomes_an_error_answer(monkeypatch):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="Traceback\nboom: db down")

    monkeypatch.setattr(subprocess, "run", fake_run)
    answer = SqlAgentCli(Path(".")).ask("q")
    assert answer.status == "error" and "boom: db down" in answer.error


def test_a_timeout_becomes_an_error_answer(monkeypatch):
    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 5)

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert SqlAgentCli(Path("."), timeout_s=5).ask("q") == AgentAnswer(
        status="error", error="no answer within 5 s"
    )
