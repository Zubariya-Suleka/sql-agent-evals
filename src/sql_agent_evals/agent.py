"""Asking sql-agent a question, as a separate program.

The evals call the agent the way a user does, through `sql-agent ask --json`, so this repo
never imports the agent's code and can score any version of it (or another agent that
prints the same JSON).
"""

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass
class AgentAnswer:
    status: str  # answered | cannot_answer | needs_clarification | error
    sql: str = ""
    answer: str = ""
    explanation: str = ""
    error: str | None = None
    run_id: str | None = None
    steps: int = 0
    seconds: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)
    trace: str | None = None

    @classmethod
    def from_cli_json(cls, data: dict[str, Any]) -> "AgentAnswer":
        final = data.get("final") or {}
        return cls(
            status=data.get("status") or "error",
            sql=final.get("sql") or "",
            answer=final.get("answer") or "",
            explanation=final.get("explanation") or "",
            error=data.get("error"),
            run_id=data.get("run_id"),
            steps=data.get("steps") or 0,
            seconds=data.get("seconds") or 0.0,
            usage=data.get("usage") or {},
            trace=data.get("trace"),
        )


class Agent(Protocol):
    def ask(self, question: str) -> AgentAnswer: ...


class SqlAgentCli:
    """Runs `uv run sql-agent ask <question> --json` inside a sql-agent checkout."""

    def __init__(
        self, agent_dir: Path, *, model: str | None = None, timeout_s: float = 1800.0
    ) -> None:
        self.agent_dir = agent_dir
        self.model = model
        self.timeout_s = timeout_s

    def command(self, question: str) -> list[str]:
        cmd = ["uv", "run", "--directory", str(self.agent_dir), "sql-agent", "ask", question]
        if self.model:
            cmd += ["--model", self.model]
        return [*cmd, "--json"]

    def ask(self, question: str) -> AgentAnswer:
        try:
            done = subprocess.run(
                self.command(question),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=self.timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return AgentAnswer(status="error", error=f"no answer within {self.timeout_s:.0f} s")
        # The CLI exits 1 when the run ends in an error but still prints its JSON.
        try:
            return AgentAnswer.from_cli_json(json.loads(done.stdout))
        except (json.JSONDecodeError, TypeError, AttributeError):
            tail = (done.stderr or done.stdout).strip().splitlines()[-3:]
            return AgentAnswer(
                status="error",
                error=f"sql-agent exited {done.returncode}: {' | '.join(tail)[:500]}",
            )
