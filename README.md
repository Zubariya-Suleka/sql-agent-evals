# sql-agent-evals

**Proves:** "evaluation frameworks" · "evaluation suites" · "evaluation pipelines"

A 100-question golden set over the Olist e-commerce data, with verified gold answers, and the pipeline that scores [sql-agent](https://github.com/Zubariya-Suleka/sql-agent) against it.

The pipeline: the runner asks the agent every question, re-runs its SQL and scores the rows; an optional LLM judge grades the words around the SQL; the report shows both; the CI gate fails a change that makes the agent worse.

```mermaid
flowchart LR
    golden[("golden.jsonl<br/>100 cases")] --> runner
    runner -->|"sql-agent ask --json"| agent["sql-agent"]
    agent --> runner
    runner -->|"re-run its SQL as agent_ro"| db[("Olist Postgres")]
    runner -->|"compare with gold rows"| results[("results.jsonl")]
    runner -.->|"--judge, via llm-gateway"| judge["LLM judge"]
    results --> report["summary.json<br/>report.html"]
    report --> gate{"gate vs<br/>baseline"}
```

## The golden set

[data/golden.jsonl](data/golden.jsonl) holds one case per line. Each answerable case has a verified result in [data/gold_results/](data/gold_results/).

| Bucket | Cases | What it tests |
|---|---|---|
| Single table, filters | 25 | counts, nulls, distinct values, ratios, intervals, top-n |
| Joins (2–4 tables) | 35 | the dataset's traps (below) |
| Aggregations and time windows | 25 | monthly series, GMV, late-delivery rate by state, running totals, median |
| Ambiguous | 8 | expected status `needs_clarification` ("Who is the best seller?") |
| Unanswerable | 7 | expected status `cannot_answer` ("profit margin": there's no cost data) |

Difficulty: 41 easy, 46 medium, 13 hard. The **smoke subset** is 10 fixed cases covering every bucket (tag `smoke`), for cheap runs while developing.

Tags mark the traps a case tests:
- `customer_unique_id`: `customer_id` is per order, the person is `customer_unique_id`.
- `fan_out`: joining orders to their items repeats each order.
- `translation`: English category names, including categories that have none.
- `late_delivery`, `null_handling`, `anti_join`, `seller_vs_customer`.

A case looks like this:

```json
{"id": "q034", "question": "For orders from customers in Roraima (RR), what is the average freight per order (the sum of freight over each order's items), in BRL rounded to 2 decimals?",
 "expected_status": "answered", "gold_sql": "SELECT round(avg(order_freight), 2) FROM (...) AS per_order",
 "check_sql": "SELECT round(sum(i.freight_value) / count(DISTINCT i.order_id), 2) FROM ...",
 "tags": ["join", "fan_out", "smoke"], "difficulty": "hard",
 "notes": "Averaging freight over item rows instead would give the average per item, not per order."}
```

## How the gold answers are verified

The plan called for checking every gold query by hand. Instead, verification is automated and repeatable, so it runs again whenever a query changes (`scripts/build_gold.py`):

1. **Two independent queries.** Every answerable case has a `check_sql` written a different way: a subquery instead of a join, `EXISTS` instead of `IN`, a window function instead of an aggregate, a different date filter. It must return the same rows as `gold_sql`. All 85 agree.
2. **No ties at a top-n cut-off.** For `ORDER BY ... LIMIT n`, the query is re-run with `LIMIT n+1`. If rows n and n+1 rank equally, several answers would be equally right, so the case fails.
3. **Runnable by the agent.** Gold SQL runs as the agent's read-only role with its 5 s timeout, and must return rows.
4. **Answers agree across cases.** Questions asked separately must add up: 2017's months (q061), quarters (q072) and running total (q071) all add up to q002's 45,101 orders. New customers per year (q070) sum to q004's 96,096 people. Known facts hold: 625 canceled orders, Black Friday 2017 as the busiest month, the median payment of 100 BRL.
5. **CI guards it.** A test fails if any gold result is stale (its SQL fingerprint no longer matches) or if the set's shape drifts from the plan.

The limit, stated plainly: each question and both of its queries come from the same author, so a misreading shared by both queries would pass. A human spot-check of a random sample would measure how often that happens.

## How results are compared

[compare.py](src/sql_agent_evals/compare.py) follows the plan. Rows are compared as multisets, and order matters only when the gold answer is ordered. Column names are ignored, and columns may come in any order. Numbers match within 1% relative tolerance, strings are trimmed and lower-cased, and a midnight timestamp equals its date.

Because of those rules, questions follow some rules of their own:
- **Name the timestamp.** For example "orders purchased in 2017", because this data has five timestamps.
- **Name the output.** Say what to return ("each state with its number of sellers") and how to return time ("the month number, 1 to 12"). A correct answer in another format would otherwise be marked wrong.
- **No two same-typed values side by side.** Since column order is ignored, a swapped pair like "late average, on-time average" would wrongly match.
- **Top-n "which" questions compare as sets** (`order_matters: false`). Listing the right 5 states in another order is still right.

## How a run is scored

[runner.py](src/sql_agent_evals/runner.py) asks [sql-agent](https://github.com/Zubariya-Suleka/sql-agent) each question through its own CLI (`sql-agent ask --json`), so this repo never imports the agent and can score any version of it. [score.py](src/sql_agent_evals/score.py) then decides pass or fail:

- **Status first.** The agent must pick the expected status. Answering "Who is the best seller?" fails, and so does refusing a question the data can answer.
- **Then the rows.** For an answered case, the agent's SQL is run again here, as the same read-only role, and its rows are compared with the stored gold result by the rules above. The answer text plays no part in pass or fail.
- **Errors count.** A run that ends without an answer (step limit, gateway error) fails with its reason.

The summary reports execution accuracy over the answered cases, status accuracy over all, how the ambiguous and unanswerable cases were handled, results by bucket and difficulty, steps and tokens.

**The LLM judge** ([judge.py](src/sql_agent_evals/judge.py), `--judge`) checks what execution accuracy can't see: whether the short answer states values that agree with the gold rows, and whether a refusal names the real gap. It runs on a different model from the agent's (gpt-oss-120b by default), so it isn't grading its own writing, at temperature 0 through llm-gateway, so a re-run is served from the cache. Its verdict sits next to the score and never changes pass or fail: a judge is a model too.

**Runs resume.** Each case is written to `results/<name>/results.jsonl` as soon as it's scored. Starting the same `--name` again skips finished cases, and the gateway cache replays model calls already made. A full run is about 480K tokens, more than two days of one model's free budget, so this matters. A run refuses to resume if the golden set changed under it.

**The report** is one self-contained `report.html` per run: the headline numbers, a table by bucket and every case with its reason, the judge's verdict, the agent's answer and SQL.

## The CI gate

[gate.py](src/sql_agent_evals/gate.py) compares a run with a committed baseline in [baselines/](baselines/) and fails if any headline metric falls more than `max_drop` below it ([gate.toml](gate.toml); 0 by default, so no smoke case may get worse). It names the cases that started failing. It also fails when the run and the baseline used different golden sets or different cases, because those numbers can't be compared. Floors (absolute minimums) are in the same file, left unset until the first real baseline.

CI has no database and no model, so on every push it checks each committed baseline alone: it must come from the current golden set and meet the floors. Editing a gold query without re-running the eval therefore turns CI red. The comparison of a new run runs locally (`just gate`), where the agent can actually be called.

## Eval runs in CI

[eval.yml](.github/workflows/eval.yml) runs the whole eval on GitHub, with no laptop involved. It starts Postgres, downloads the Olist dataset from Kaggle, loads it with sql-agent's loader, and re-runs every gold query to confirm that this copy of the data gives the stored gold results. Then it starts llm-gateway in front of Groq, runs the smoke cases (or all 100), and builds the report and a baseline. Each run's status, logs, results, `report.html` and baseline are committed to the `eval-results` branch. It needs the `GROQ_API_KEY` repository secret; `KAGGLE_USERNAME` and `KAGGLE_KEY` are used only if Kaggle refuses the anonymous download. Start it from the Actions tab (**eval**, then **Run workflow**).

## Results

No scored run yet. The first smoke run, and the baseline from it, come next.

## Run it

Needs the Olist Postgres from [sql-agent](https://github.com/Zubariya-Suleka/sql-agent) (`just db up`, `just load` there).

```
git clone https://github.com/Zubariya-Suleka/sql-agent-evals
cd sql-agent-evals
cp .env.example .env
just setup
just build-gold     # re-run and re-verify every gold query
just test           # runs without a database, as in CI
```

Scoring the agent also needs [llm-gateway](https://github.com/Zubariya-Suleka/llm-gateway) running with a Groq key, and a sql-agent checkout next to this one (`SQL_AGENT_DIR` in `.env`):

```
just eval-smoke                  # 10 cases -> results/smoke/report.html
just eval-smoke --judge          # same, with the LLM judge
just eval full                   # all 100; run it again to resume
just baseline                    # make results/smoke the committed baseline
just gate                        # compare results/smoke with baselines/smoke.json
```
