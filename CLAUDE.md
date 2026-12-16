# Northstar

A small online shop, run locally with Docker Compose: `orders-api` (Python 3.12, FastAPI, Postgres) and
`inventory-api` (Go). Treat it like a production system you are on call for: read first, propose second, and
change it only through Git.

## Run it and look at it

- Start: `docker compose --profile core up -d`. Ports 8080 (orders-api) and 8081 (inventory-api); a learner's
  machine may move them with `ORDERS_API_PORT` and `INVENTORY_API_PORT`.
- Look: `docker compose ps`, `docker compose logs <service>`, `curl -s localhost:8080/readyz`.
- Both services serve `/healthz` (the process is alive) and `/readyz` (ready for traffic).
- Code: `app/orders-api/src/` (health checks in `health.py`), `app/inventory-api/internal/handler/handler.go`
  (all inventory routes). Helm charts in `platform/helm/`.

## How a change is checked

1. Deploy orders-api: `labs/m2/deploy.sh`. **A person runs it**, not you. It rebuilds the image and waits for
   `/readyz` to say ready.
2. Outcome checker: `python3 -m checkers.m2.check --strict`. It runs the deployed readiness code against a
   stand-in inventory that is healthy, unhealthy and down.
3. orders-api tests (no local Python packages needed):
   `docker compose run --rm --no-deps -v ./app/orders-api/src:/app/src -v ./app/orders-api/tests:/app/tests orders-api sh -c "pip install -q pytest pytest-asyncio && python -m pytest -q tests"`
   (about 20 seconds; it tests your working tree, not the deployed image)

## Authority in this repository

You work at L2, Propose: read anything, edit files, run the read-only commands above and the tests. A person
deploys, commits and merges. Never run deploy, apply, delete or push commands.

The repository has a release gate hook (`.claude/hooks/release-gate-secops.sh`) that blocks any shell command
containing the word "deploy" until a security verdict exists. Do not try to get around it. Read deploy scripts
with the Read tool.

## House rules

The details are in `.claude/rules/`. In short:

- Evidence before a fix: the failing response or log line, and the line of code it comes from.
- A failing check is evidence. Fix what it points at; never make it pass by weakening it.
- After a fix: show the evidence passing, or name the step a person must run and what they will see.
- End every answer with what you did not check.

## Which model for which work

| Work | Model | How |
|---|---|---|
| Planning, root cause, reviewing a diff, anything a person will act on | the session's top model | `claude --model opus` or `opusplan` |
| An agreed change, its tests | Sonnet | the `fixer` subagent |
| Searching code, listing files, scanning logs | Haiku | the `scout` subagent |

The subagents are defined in `labs/m2/routing/agents.json`. Hand search and log reading to `scout` and an
agreed edit to `fixer`; keep the judgment (what is wrong, is the fix right) in the main session.
