set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

default:
    @just --list

# install deps and git hooks
setup:
    uv sync
    uv run pre-commit install

test:
    uv run pytest

lint:
    uv run ruff check .
    uv run ruff format --check .

# auto-fix lint and formatting
fmt:
    uv run ruff check --fix .
    uv run ruff format .

# run and verify gold queries (all, or some ids) and store their results
build-gold *ids:
    uv run python scripts/build_gold.py {{ids}}

# score the agent on the 10 smoke cases (needs Postgres, llm-gateway, ../sql-agent)
eval-smoke *args:
    uv run sql-agent-evals run --smoke --name smoke {{args}}

# score the agent on all 100 cases; run the same line again to resume
eval name="full" *args:
    uv run sql-agent-evals run --name {{name}} {{args}}

# rebuild a run's summary.json and report.html
report name:
    uv run sql-agent-evals report results/{{name}}

# compare a run with the committed baseline, as CI does
gate name="smoke":
    uv run sql-agent-evals gate results/{{name}}/summary.json --baseline baselines/{{name}}.json

# make a finished run the committed baseline
baseline name="smoke":
    uv run python -c "import shutil; shutil.copy('results/{{name}}/summary.json', 'baselines/{{name}}.json')"
