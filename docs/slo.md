# relay objectives

Source of truth: `observability/slo.toml`. The alerts in `observability/prometheus/rules/slo.yml` are generated from it
by `burn_rules.py generate`; never edit them by hand. **The numbers are proposals that have not been measured**: no
real traffic has been counted yet.

> **Lab time scale.** `time_scale = 12` makes every alert window 12 times shorter (the 1 h fast-burn window is 5 m)
> so a fault can be seen in minutes. It is for the local Compose stack only. In production set `time_scale = 1`,
> regenerate the rules, and the windows are the real ones.

## accept-delivery

- **User action:** a partner service hands relay a delivery to send (`POST /deliveries`).
- **Code path:** `src/api.ts:createDelivery`.
- **SLI:** of the `POST /deliveries` responses, the share that are not 5xx (`http_requests_total`, process `relay-api`).
- **Objective: 99.9%** over 30 days (1 failure in 1,000). A 202 means relay owns the delivery. A failure means the
  caller has to keep the delivery and retry on its own, so this step is held to the tighter number. Redis is the only
  dependency and relay does not retry the enqueue, so every Redis error becomes a 503.
- **What a failure looks like to a customer:** `503 {"error":"the queue is not available"}` (Redis refused the enqueue)
  or `500 {"error":"internal error"}`. The delivery was not accepted.
- **Not failures:** `400` (body not JSON, URL not http(s)) and `403` (host not in `RELAY_ALLOWED_HOSTS`) are the
  service refusing bad input correctly.
- **Does not cover:** latency (a slow 202 is a success here; the dashboard shows p50/p95/p99 for looking only); the
  other routes (`/healthz`, `/readyz`, `/stats`); anything after the 202.

## deliver-to-target

- **User action:** a queued delivery reaches the partner's URL, with retries. This is what relay exists to do.
- **Code path:** `src/worker.ts:runOnce` (the attempt itself is `src/deliver.ts:deliver`).
- **SLI:** of the deliveries that finish, the share that are not dead-lettered after the retries
  (`relay_deliveries_total`, process `relay-worker`). Finished means `delivered`, `rejected` or `dead`; `retried` is
  an attempt, not an ending, and is left out.
- **Objective: 99%** over 30 days (1 delivery in 100 may be abandoned). It is looser than the API because the target
  is a partner's endpoint that relay does not control. Each delivery gets `MAX_ATTEMPTS`=5 attempts with doubling
  backoff (1, 2, 4, 8 s by default), so a partner blip shorter than about 15 s does not kill a delivery. It dies only
  when every attempt fails.
- **What a failure looks like to a customer:** the partner never receives the webhook; the delivery sits on the
  dead-letter list (`relay:dead`) and is not tried again.
- **Not a failure (decided):** `rejected`, the partner answering with its own 4xx other than 408/429. That is the
  partner's refusal. It is counted as finished, and as good.
- **Does not cover:** how long a delivery took to arrive (that is `delivery-freshness`, below); a partner that
  answers 2xx and drops the message; a worker that is down and delivers nothing. This objective counts only
  deliveries that end, so it stays silent then; `delivery-freshness` is what pages.

## delivery-freshness

- **User action:** a delivery a partner handed to relay leaves relay promptly, even when the worker is down or stuck.
- **Code path:** `src/worker.ts:runOnce` (the consumer); the gauge is read in `src/queue.ts:RedisQueue.backlog` and
  exported by `src/metrics.ts:exportBacklog`, served by `relay-api`.
- **SLI:** the age of the oldest unfinished delivery, `relay_backlog_oldest_age_seconds`, measured from the
  delivery's `createdAt`, the moment the partner handed it to relay. A delivery counts while it is pending, held by a
  worker or waiting in retry backoff; dead-lettered deliveries do not count. It is 0 when nothing waits.
  `relay_backlog_depth{state}` shows how many.
- **Objective: no delivery waits longer than 60 s.** The 60 s is the promise decided by the owner, not derived from
  the retry backoff or the poll interval, and not measured against normal operation. `DeliveryFreshnessBacklogStale`
  pages when the age stays above 60 s for 25 s at the lab time scale (the same fast-burn short window,
  5 m in production); a stopped worker therefore pages about 85 to 90 s after the oldest delivery was handed over.
  `DeliveryFreshnessBacklogUnmeasured` pages when the gauge is absent for 25 s.
- **Why the gauge is on the API:** `relay-api` keeps running when the worker stops, and the value is read from Redis
  when `/metrics` is scraped, not by a timer the worker owns. If Redis cannot be read, the scrape fails (500) rather
  than report 0, so a Redis outage shows as `BacklogUnmeasured`, not as a healthy queue.
- **What a failure looks like to a customer:** the partner's webhook arrives late, or not at all while the worker is
  stopped; deliveries pile up and the age grows.
- **Does not cover:** a delivery that finishes late but after the queue has drained (the alert is about the oldest
  waiting delivery now, and fires only while it still waits); latency of a single attempt (see the dashboard);
  deliveries lost from Redis. A retry promoted back to the head of `pending` can be older by `createdAt` than the
  tail the gauge reads, so it may be seen up to the retry lifetime late; the tail catches up as it ages.
  A delivery on its later attempts counts its whole life from `createdAt` (retries add to age), as decided. A
  partner that is down for a long time can push deliveries over 60 s through retries alone and page this alert
  while the worker is healthy; that is a signal to read the `deliver-to-target` panels, not a worker fault.
