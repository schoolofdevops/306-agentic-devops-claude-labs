# M2: Using Claude effectively for ops work

The project guide is on the course site (Module 2, "Project"). The files here:

| Path | What it is |
|---|---|
| `deploy.sh` | the deploy: rebuild orders-api, restart it, wait for `/readyz` to say ready |
| `reset.sh` | start state (the fault back), `--all`, `answer` (skip-forward from `solution/m2`), `wrong-fix` |
| `telemetry/` | Prometheus and Grafana for Claude Code's own OpenTelemetry metrics: cost by model |
| `routing/` | the same job all on the top model and routed to cheaper subagents |
| `litellm/` | optional demo: the open-source LiteLLM gateway for team setups (needs an API key) |

The outcome checker is `python3 -m checkers.m2.check` (see `checkers/m2/README.md`).
`checks.json` and `deep-dive.checks.json` are from the course's first edition and are not used by this project.
