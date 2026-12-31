"""The CI gate: an eval run fails if it is worse than the committed baseline.

Two kinds of check, both from gate.toml:
- floors: absolute minimums (pass rate, execution accuracy, ...), off until set;
- regression: no metric may drop more than `max_drop` below the baseline, and the run
  must use the same golden set as the baseline (otherwise the numbers aren't comparable).
"""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

METRICS = ("pass_rate", "execution_accuracy", "status_accuracy", "decline_accuracy")


@dataclass
class GateResult:
    failures: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures


def load_gate_config(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def check(
    summary: dict[str, Any],
    *,
    config: dict[str, Any],
    baseline: dict[str, Any] | None = None,
    golden_fingerprint: str | None = None,
) -> GateResult:
    result = GateResult()
    if golden_fingerprint and summary.get("golden_fingerprint") != golden_fingerprint:
        result.failures.append(
            f"run used golden set {summary.get('golden_fingerprint')}, but the golden set is "
            f"now {golden_fingerprint}: re-run the eval"
        )

    floors = config.get("floors", {})
    for metric, floor in floors.items():
        if metric == "max_agent_errors":
            if summary.get("agent_errors", 0) > floor:
                result.failures.append(f"{summary['agent_errors']} agent errors, at most {floor}")
            continue
        value = summary.get(metric)
        if value is not None and value < floor:
            result.failures.append(f"{metric} {value:.0%} is below the floor of {floor:.0%}")

    if baseline is None:
        result.notes.append("no baseline to compare with")
        return result
    if baseline.get("golden_fingerprint") != summary.get("golden_fingerprint"):
        result.failures.append("baseline and run used different golden sets: refresh the baseline")
        return result
    if set(baseline.get("case_passed", {})) != set(summary.get("case_passed", {})):
        result.failures.append("baseline and run scored different cases (e.g. smoke vs full)")
        return result

    max_drop = config.get("regression", {}).get("max_drop", 0.0)
    for metric in METRICS:
        now, before = summary.get(metric), baseline.get(metric)
        if now is None or before is None:
            continue
        if now < before - max_drop - 1e-9:
            result.failures.append(f"{metric} fell from {before:.0%} to {now:.0%}")
        elif now != before:
            result.notes.append(f"{metric}: {before:.0%} -> {now:.0%}")

    was, now_passed = baseline.get("case_passed", {}), summary.get("case_passed", {})
    newly_failing = sorted(c for c, ok in now_passed.items() if was.get(c) and not ok)
    newly_passing = sorted(c for c, ok in now_passed.items() if ok and not was.get(c))
    if newly_failing:
        result.notes.append(f"now failing: {', '.join(newly_failing)}")
    if newly_passing:
        result.notes.append(f"now passing: {', '.join(newly_passing)}")
    return result
