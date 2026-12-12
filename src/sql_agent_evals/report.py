"""Summary numbers and a self-contained HTML report for one eval run."""

import hashlib
import html
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from sql_agent_evals.cases import BUCKETS


def golden_fingerprint(data_dir: Path) -> str:
    """Changes whenever a case or a gold result changes: a baseline from another golden
    set can't be compared with this one."""
    digest = hashlib.sha256((data_dir / "golden.jsonl").read_bytes())
    for path in sorted((data_dir / "gold_results").glob("*.json")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def read_records(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _rate(passed: int, total: int) -> float | None:
    return round(passed / total, 4) if total else None


def summarize(records: list[dict[str, Any]], *, meta: dict[str, Any]) -> dict[str, Any]:
    scores = [r["score"] for r in records]
    answered = [s for s in scores if s["expected_status"] == "answered"]
    declined = [s for s in scores if s["expected_status"] != "answered"]

    def group(key: str) -> dict[str, dict[str, Any]]:
        out: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for s in scores:
            out[str(s[key])].append(s)
        return {
            k: {
                "cases": len(v),
                "passed": sum(s["passed"] for s in v),
                "pass_rate": _rate(sum(s["passed"] for s in v), len(v)),
            }
            for k, v in sorted(out.items())
        }

    verdicts = [r["judge"]["verdict"] for r in records if r.get("judge")]
    usage = defaultdict(int)
    for r in records:
        for key, value in (r["answer"].get("usage") or {}).items():
            if isinstance(value, int):
                usage[key] += value
    return {
        **meta,
        "cases": len(scores),
        "passed": sum(s["passed"] for s in scores),
        "pass_rate": _rate(sum(s["passed"] for s in scores), len(scores)),
        "execution_accuracy": _rate(
            sum(bool(s["execution_match"]) for s in answered), len(answered)
        ),
        "status_accuracy": _rate(sum(s["status_ok"] for s in scores), len(scores)),
        "decline_accuracy": _rate(sum(s["passed"] for s in declined), len(declined)),
        "agent_errors": sum(s["status"] == "error" for s in scores),
        "by_bucket": {b: v for b, v in group("bucket").items()},
        "by_difficulty": group("difficulty"),
        "judge": {
            "judged": len(verdicts),
            "pass": verdicts.count("pass"),
            "fail": verdicts.count("fail"),
            "error": verdicts.count("error"),
            "pass_rate": _rate(
                verdicts.count("pass"), verdicts.count("pass") + verdicts.count("fail")
            ),
        },
        "steps_mean": round(sum(r["answer"].get("steps") or 0 for r in records) / len(records), 2)
        if records
        else None,
        "seconds_total": round(sum(r["answer"].get("seconds") or 0 for r in records), 1),
        "tokens": dict(usage),
        # Per case, so the gate can name exactly which cases got worse.
        "case_passed": {s["id"]: s["passed"] for s in sorted(scores, key=lambda s: s["id"])},
    }


def _pct(value: float | None) -> str:
    return "–" if value is None else f"{100 * value:.0f}%"


def render_html(summary: dict[str, Any], records: list[dict[str, Any]]) -> str:
    e = html.escape
    bucket_rows = "".join(
        f"<tr><td>{e(b)}</td><td>{v['cases']}</td><td>{v['passed']}</td>"
        f"<td>{_pct(v['pass_rate'])}</td></tr>"
        for b in BUCKETS
        if (v := summary["by_bucket"].get(b))
    )
    case_rows = []
    for r in sorted(records, key=lambda r: r["score"]["id"]):
        s, a, j = r["score"], r["answer"], r.get("judge") or {}
        mark = "pass" if s["passed"] else "fail"
        case_rows.append(
            f"<tr class='{mark}'><td>{e(s['id'])}</td><td>{e(s['bucket'])}</td>"
            f"<td>{e(s['expected_status'])}</td><td>{e(s['status'])}</td>"
            f"<td>{mark}</td><td>{e(s['reason'])}</td>"
            f"<td>{e(j.get('verdict', ''))} {e(j.get('reason', ''))}</td>"
            f"<td><details><summary>{e(r['question'][:80])}</summary>"
            f"<p><b>Answer:</b> {e(a.get('answer') or a.get('error') or '')}</p>"
            f"<pre>{e(a.get('sql') or '')}</pre></details></td></tr>"
        )
    tokens = summary.get("tokens") or {}
    judge = summary["judge"]
    headline = [
        ("Execution accuracy (answered cases)", _pct(summary["execution_accuracy"])),
        ("Right status (answer, clarify or decline)", _pct(summary["status_accuracy"])),
        ("Ambiguous and unanswerable handled", _pct(summary["decline_accuracy"])),
        ("Judge: answer text agrees", f"{_pct(judge['pass_rate'])} of {judge['judged']} judged"),
        ("Agent errors", str(summary["agent_errors"])),
        ("Steps per question", str(summary["steps_mean"])),
        (
            "Tokens sent",
            f"{tokens.get('prompt', 0):,} prompt ({tokens.get('cached', 0):,} prompt-cached)"
            f" + {tokens.get('completion', 0):,} completion",
        ),
    ]
    headline_rows = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in headline)
    byline = " · ".join(
        [
            str(summary.get("started_at", "")),
            f"agent model {summary.get('agent_model') or 'default'}",
            f"judge {summary.get('judge_model') or 'off'}",
            f"golden set {summary.get('golden_fingerprint', '')}",
        ]
    )
    columns = ("Id", "Bucket", "Expected", "Got", "Result", "Why", "Judge", "Question")
    header = "".join(f"<th>{c}</th>" for c in columns)
    name = e(str(summary.get("name", "")))
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>sql-agent eval: {name}</title>
<style>
body {{ font: 14px/1.45 system-ui, sans-serif; margin: 2rem; color: #1d1d1f; }}
table {{ border-collapse: collapse; margin: 1rem 0; }}
th, td {{ border: 1px solid #ddd; padding: .35rem .6rem; text-align: left; vertical-align: top; }}
th {{ background: #f5f5f7; }} tr.fail td:nth-child(5) {{ color: #b3261e; font-weight: 600; }}
tr.pass td:nth-child(5) {{ color: #1b6e2e; }} pre {{ white-space: pre-wrap; margin: 0; }}
.big {{ font-size: 2rem; font-weight: 600; margin-right: 2rem; }}
</style></head><body>
<h1>sql-agent eval: {name}</h1>
<p>{e(byline)}</p>
<p><span class="big">{_pct(summary["pass_rate"])}</span>
passed ({summary["passed"]} of {summary["cases"]})</p>
<table>{headline_rows}</table>
<h2>By bucket</h2>
<table><tr><th>Bucket</th><th>Cases</th><th>Passed</th><th>Rate</th></tr>{bucket_rows}</table>
<h2>Cases</h2>
<table><tr>{header}</tr>
{"".join(case_rows)}</table>
</body></html>
"""


def write_report(run_dir: Path) -> dict[str, Any]:
    records = read_records(run_dir / "results.jsonl")
    meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    summary = summarize(records, meta=meta)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (run_dir / "report.html").write_text(render_html(summary, records), encoding="utf-8")
    return summary
