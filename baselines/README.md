# Baselines

Committed `summary.json` files from real eval runs. CI checks each one still matches the
golden set and the floors in `../gate.toml`; `just gate` compares a new run against it.

To make one: `just eval-smoke`, look at `results/smoke/report.html`, then `just baseline`.
