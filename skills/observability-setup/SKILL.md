---
name: observability-setup
description: Northstar's way to make a service measurable and to alert on what customers feel - instrument it (request counter and latency histogram by route and status), scrape it with Prometheus, choose service level objectives from the code (each tied to a user action and the code path that serves it), generate multi-window burn-rate alerts with scripts/burn_rules.py, and keep one Grafana dashboard per service as code. Use when asked to add metrics, instrumentation, Prometheus, Grafana, a dashboard, SLIs, SLOs, an error budget, burn-rate alerts or alerting for a service. Do not use it to investigate a live incident or to silence an alert.
---

# Measure what customers do, then alert on it

A dashboard with every metric answers nothing. Start from what a customer does, find the code that serves it, and
measure that. Thresholds come from an objective and a script, never from a guess.

## 1. Read the code first (write nothing yet)

List, as a table: each **user action** (what a customer does: "places an order"), the **route** that serves it, the
**code path** behind it (`file:function`), the statuses the code returns and which of them are failures, and what
the route calls (database, another service). Show the table before you change anything. Health checks, admin routes
and `/metrics` are not user actions.

## 2. Instrument every service

Follow `reference/instrumentation.md` exactly: `http_requests_total{method,route,status}` and
`http_request_duration_seconds{method,route}`, route = the template, status = the code, unhandled exceptions counted
as 500, `/metrics` on the service's port, the series an objective reads created at 0 before the first error, the
route resolved even when a middleware answers before routing, and `/metrics` outside any fault harness. Pin the
library in the dependency file. Add one unit test per service and
run the whole suite. Do not change what the service does. In Northstar's sandbox you may write only in the
repository and `$TMPDIR`: point tool caches there (`UV_CACHE_DIR`, `GOMODCACHE`, `GOCACHE`, `GOPATH`), and run the
Python tests with `uv` (pip cannot reach PyPI through the sandbox).

## 3. The stack

Copy `templates/` into the repository root as they are (`compose.observability.yaml`, `observability/`). Add one
scrape job per service to `observability/prometheus/prometheus.yml`, named after the compose service. Do not change
images, ports or memory limits. The person starts the stack (`labs/m9/up.sh`); you do not run Docker.

## 4. Objectives: `observability/slo.toml`

Follow `reference/slo-format.md`. At least one objective per service, each with `user_action`, `code_path`, the
`total` and `errors` selectors on its route, `objective` and `why`.
- A 4xx the code returns on purpose (409 insufficient stock, 404 unknown product, 422 bad input) is not a failure.
- If a service calls another, say in `why` what the caller does when the call fails (retries? which status?).
  Retries multiply the dependency's error count: set its number from the blip test, not from "a dependency must be
  stricter than its caller".
- Propose the number with its reason; the person decides it. Never present a number as measured unless you
  measured it.
- `time_scale = 12` only in a lab, and say so in `docs/slo.md`.

## 5. Alerts: generated, never written

```bash
python3 <this skill>/scripts/burn_rules.py explain observability/slo.toml
python3 <this skill>/scripts/burn_rules.py generate observability/slo.toml --out observability/prometheus/rules/slo.yml
python3 <this skill>/scripts/burn_rules.py check observability/slo.toml observability/prometheus/rules/slo.yml
```

Never write or edit a threshold, a window or an alert expression yourself. To change an alert, change the objective
in `slo.toml` and generate again. Run each command on its own (not chained).

## 6. A dashboard per service, as code

`observability/grafana/dashboards/<service>.json`, uid `<service>`, loaded into the Northstar folder.
- **The first row answers the question** for that service's objective: "can customers <user action>?" The SLI now
  (good / total over 5 minutes) against the objective, the error budget left, and the fast-burn ratio. Panel titles
  are questions or plain statements, not metric names.
- Then requests and errors by route, and latency percentiles for the objective's route. At most eight panels.
- Use only metrics that exist: run every panel's query against Prometheus (the Grafana MCP server's
  `query_prometheus`) before you commit the file.
- Drafts made through the Grafana MCP server go in the **Scratch (Claude)** folder only (uid `scratch`); the token
  cannot write anywhere else, and the committed JSON is the record.

## 7. `docs/slo.md`

One section per objective, headed by its `name`: the user action, the code path, the SLI in words, the number and
why, what the failure looks like to a customer, and what this objective does **not** cover (latency, if it measures
only errors; a failure that returns 200).

## 8. Prove it

The person runs the outcome checker (`python -m checkers.m9.check all --repo .` in the labs repository): a 10-second
blip must not page, a real fault must page within the fast-burn window, and every objective must count the failures
its service returned. A quiet objective that counted nothing proves nothing.

## 9. Report

What is measured on each service; each objective, its number and why; the alert arithmetic (`explain`'s output);
what is not covered yet. Commit in small steps (instrumentation, stack, objectives and alerts, dashboards, document).
