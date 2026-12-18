# Instrumentation: what every service exposes

The reference for `SKILL.md`. One convention for every service, so one query works on all of them.

## The two metrics

| Metric | Type | Labels | Counts |
|---|---|---|---|
| `http_requests_total` | counter | `method`, `route`, `status` | every response the service sends, including the 500s from unhandled exceptions |
| `http_request_duration_seconds` | histogram | `method`, `route` | the time from request to response |

Prometheus adds `job` (the scrape job, named after the service) and `instance`. Do not add a `service` label of your own.

- **`route` is the route template, never the raw path**: `/api/v1/orders/{order_id}`, not `/api/v1/orders/1734`. A raw
  path makes one time series per order id (high cardinality) and Prometheus runs out of memory.
  FastAPI: `request.scope["route"].path` after the call (unmatched requests: `"unmatched"`). chi:
  `chi.RouteContext(r.Context()).RoutePattern()` after `next.ServeHTTP` (empty when nothing matched: use `"unmatched"`).
- **`status` is the numeric code as a string** (`"200"`, `"409"`, `"503"`). Do not collapse it to `2xx`: an objective
  decides which codes are failures, and it needs the codes.
- **Count the failures you cannot see in a handler.** An exception that escapes the route becomes a 500 in the server,
  after your code. The middleware catches it, counts `status="500"`, and raises it again.
- **Buckets include every latency threshold you may set an objective on.** A histogram can only answer "how many
  requests were faster than X" when X is a bucket boundary. Check the defaults of the client library against the
  thresholds in `observability/slo.toml`.
- **Create the series an objective reads before the first error.** For every route an objective names, create the
  counter at 0 at start for the success status and the failure statuses it can return (`200`, `500`, `503`). A series
  that appears with its first error has no earlier sample, and `rate()` misses those errors.
- **A middleware that answers before routing leaves the route empty.** Fault injection, authentication or rate
  limiting written as router-wide middleware answers before the router picks a route: chi's `RoutePattern()` is
  empty. Resolve the template with the router (`routes.Match(chi.NewRouteContext(), method, path)`), or every such
  failure lands on `route="unmatched"` and no objective sees it.
- **A test harness must not answer `/metrics`.** If fault injection fails the scrape too, the failures it injects
  never reach Prometheus. (A real outage that fails `/metrics` shows as `up == 0`: alert on that separately.)
- **`/metrics` is served on the service's own port**, without authentication, for Prometheus on the same network. It
  is not exposed outside it in production.
- Health checks and `/metrics` are counted like any request. That is why an objective always selects its `route`:
  a ratio over all requests is diluted by probes that always succeed.

## Queues and workers

A worker has no request to count, and a queue is measured by what waits in it. An outcome counter alone is not
enough: it counts only jobs that end, so when the worker stops, nothing ends, the counter is flat and nothing pages.

- **One outcome counter per kind of job**, with a `result` label for how the job ended:
  `<app>_<jobs>_total{result}` (relay: `relay_deliveries_total{result="delivered|retried|rejected|dead"}`). Decide
  from the code which results *end* a job and which of those are failures: a retry is an attempt, not an ending, and
  the other side's own refusal (a partner's 4xx) is not our failure. Create every `result` at 0 at start, as for
  HTTP statuses. An objective's `total` selects only the ending results.
- **The backlog as two gauges**, read from the queue itself, never counted by the worker:
  - `<app>_backlog_depth`: items waiting (add a `state` label if the queue has waiting, delayed and dead lists).
  - `<app>_backlog_oldest_age_seconds`: now minus the enqueue time of the oldest waiting item. **0 when the queue is
    empty**, never absent. Store the enqueue time in the job, or use the queue's own field (SQS
    `ApproximateAgeOfOldestMessage`, a `created_at` column).
  Depth says how much is waiting; age says how long, which is what a customer feels and what an objective can
  bound. Alert on age, show depth.
- **Export the gauges from a process that keeps running when the worker stops.** Not from the worker: stop it and
  its metrics vanish with it, at the one moment you need them. Use the API (it already holds the queue connection)
  or a small exporter of its own. Compute them at scrape time (a collector that reads the queue when `/metrics` is
  requested), not in a timer the worker owns. If the queue cannot be read, fail the scrape rather than report 0; the
  generated `...BacklogUnmeasured` alert catches the absent gauge. Put that process's job name in the objective's
  `age` selector.
- **A metrics-only port when a process has no HTTP server.** Start a minimal listener whose only route is
  `GET /metrics` (404 for everything else), on a port from configuration (`METRICS_PORT`, default 9100), reachable
  on the compose network and not published. Start it before the work loop and keep it up while the loop retries or
  sleeps. Add a scrape job for it. (Python: `prometheus_client.start_http_server(port)`; Go: a goroutine with
  `http.ListenAndServe` and `promhttp.Handler()`; Node: `http.createServer` serving `registry.metrics()`.)
- **A test**: process one job that succeeds and one that fails for good, read the worker's metrics and find both
  `result` lines; enqueue a job with no worker running and find the depth at 1 and an age above 0 on the process
  that exports them.

## Libraries (pin the version in the dependency file)

- Python: `prometheus-client` (`from prometheus_client import Counter, Histogram, make_asgi_app`); mount
  `make_asgi_app()` at `/metrics`, count in an HTTP middleware.
- Go: `github.com/prometheus/client_golang` (`prometheus`, `promauto`, `promhttp`); a chi middleware, and
  `r.Handle("/metrics", promhttp.Handler())`.

## A test for each

One unit test per service: send a request that succeeds and one that fails, read `/metrics`, and find both lines with
their `route` template and `status`. Run the service's whole test suite after the change.
