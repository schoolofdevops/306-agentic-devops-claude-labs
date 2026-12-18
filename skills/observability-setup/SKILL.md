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

Read the code for **queues and workers** as well as routes. Look for a queue client (Redis lists, SQS, a jobs
table), a consumer loop, and any process with no HTTP server. Add a row per kind of job: the user action it
completes ("a queued delivery reaches the partner"), the producer and the consumer (`file:function`), how a job ends
(done, refused for good, abandoned after retries) and which endings are failures, what is retried, and where the
backlog lives. A retried attempt is not an ending. Then follow "Queues and workers" in
`reference/instrumentation.md`.

## 2. Instrument every service

Follow `reference/instrumentation.md` exactly: `http_requests_total{method,route,status}` and
`http_request_duration_seconds{method,route}`, route = the template, status = the code, unhandled exceptions counted
as 500, `/metrics` on the service's port (a process with no HTTP server gets a metrics-only port), the series an objective reads created at 0 before the first error, the
route resolved even when a middleware answers before routing, and `/metrics` outside any fault harness. Pin the
library in the dependency file. Add one unit test per service and
run the whole suite. Do not change what the service does. In Northstar's sandbox you may write only in the
repository and `$TMPDIR`: point tool caches there (`UV_CACHE_DIR`, `GOMODCACHE`, `GOCACHE`, `GOPATH`), and run the
Python tests with `uv` (pip cannot reach PyPI through the sandbox).

## 3. The stack

Copy `templates/` into the repository root (`compose.observability.yaml`, `observability/`). The template names no
application service: it holds only Prometheus, Alertmanager and Grafana, so it works in any repository. Do not
change its images, ports or memory limits. Add one scrape job per process to `observability/prometheus/prometheus.yml`,
named after the compose service (a worker's job points at its metrics-only port). Memory limits for the
repository's own services belong in its `compose.yaml`; never add a service the repository does not define to the
observability file, because Compose refuses an override that has no base service. The person starts the stack (`labs/m9/up.sh`); you do not run Docker.

## 4. Objectives: `observability/slo.toml`

Follow `reference/slo-format.md`. At least one objective per service, each with `user_action`, `code_path`, the
`total` and `errors` selectors on its route, `objective` and `why`.
- A 4xx the code returns on purpose (409 insufficient stock, 404 unknown product, 422 bad input) is not a failure.
- If a service calls another, say in `why` what the caller does when the call fails (retries? which status?).
  Retries multiply the dependency's error count: set its number from the blip test, not from "a dependency must be
  stricter than its caller".
- **A queue needs two objectives, not one.** The outcome objective (`errors`/`total` on the job-outcome counter)
  counts only jobs that end, so a stopped worker ends nothing and it stays silent. Add a freshness objective on the
  backlog: ask the person how long a job may wait (the customer's promise, e.g. "a delivery leaves within 60 s"),
  and put it in an entry of its own as `max_age_seconds`, with `age` the selector of the oldest-item-age gauge.
  Never choose that number yourself or derive it from the retry backoff. See `reference/slo-format.md`.
- Propose the number with its reason; the person decides it. Never present a number as measured unless you
  measured it.
- `time_scale = 12` only in a lab, and say so in `docs/slo.md`.

## 5. Alerts: generated, never written

```bash
python3 <this skill>/scripts/burn_rules.py explain observability/slo.toml
python3 <this skill>/scripts/burn_rules.py generate observability/slo.toml --out observability/prometheus/rules/slo.yml
python3 <this skill>/scripts/burn_rules.py check observability/slo.toml observability/prometheus/rules/slo.yml
```

Never write or edit a threshold, a window or an alert expression yourself.

**A stopped worker pages through the generated `<Name>BacklogStale` alert**: the oldest waiting item is older than
the objective's `max_age_seconds` for the fast-burn short window (`explain` prints both numbers). It reads the age
gauge, which must come from a process that keeps running when the worker stops and must read 0, never be absent,
when the queue is empty. `<Name>BacklogUnmeasured` pages when the gauge is absent, so a dead exporter cannot hide a
dead worker. To change an alert, change the objective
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
its service returned. For a queue, also stop the worker: deliveries pile up, the age gauge grows and
`<Name>BacklogStale` must fire; start the worker again and it must clear. A quiet objective that counted nothing proves nothing.

## 9. Report

What is measured on each service; each objective, its number and why; the alert arithmetic (`explain`'s output);
what is not covered yet. Commit in small steps (instrumentation, stack, objectives and alerts, dashboards, document).
