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

## Libraries (pin the version in the dependency file)

- Python: `prometheus-client` (`from prometheus_client import Counter, Histogram, make_asgi_app`); mount
  `make_asgi_app()` at `/metrics`, count in an HTTP middleware.
- Go: `github.com/prometheus/client_golang` (`prometheus`, `promauto`, `promhttp`); a chi middleware, and
  `r.Handle("/metrics", promhttp.Handler())`.

## A test for each

One unit test per service: send a request that succeeds and one that fails, read `/metrics`, and find both lines with
their `route` template and `status`. Run the service's whole test suite after the change.
