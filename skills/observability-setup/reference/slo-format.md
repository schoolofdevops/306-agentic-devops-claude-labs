# `observability/slo.toml`: the objectives, and nothing invented

`scripts/burn_rules.py` reads this file and writes `observability/prometheus/rules/slo.yml`. Every field below is
required; the script refuses a file that leaves one out.

```toml
period_days = 30              # the burn-rate table is written for 30 days
time_scale = 12               # LAB ONLY: windows 12 times shorter (1h -> 5m). 1 in production
scrape_interval_seconds = 5   # must match prometheus.yml; the shortest window must hold 4 scrapes

[[slo]]
name = "checkout-payment"                 # lower-case, dashes; becomes the alert name (CheckoutPaymentFastBurn)
service = "payments-api"                  # the scrape job
user_action = "a customer pays for the basket (Pay button, POST /api/pay)"
code_path = "payments-api/app/pay.py:pay" # file:function or file:route; the checker looks for both in the repo
objective = 0.999                         # the share of attempts that must succeed over 30 days
total = 'http_requests_total{job="payments-api",method="POST",route="/api/pay"}'
errors = 'http_requests_total{job="payments-api",method="POST",route="/api/pay",status=~"5.."}'
why = "..."                               # why this action, and why this number (see below)
```

(The example is a different shop on purpose: Northstar's objectives are yours to choose.)

**`errors` or `good`, never both.** `errors` counts the attempts that failed. For an objective about speed, count the
attempts that were fast enough instead: `good` is the histogram bucket at the threshold (`..._bucket{...,le="1.0"}`,
which must be a bucket boundary the service really exports) and `total` is the histogram's `..._count` with the same
labels. The script turns `good` into `1 - good/total`.

## A queue's freshness objective

An outcome objective on a worker counts jobs that end, so a stopped worker leaves it silent: nothing ends, so no
error ratio burns. Bound the backlog in an entry of its own with two more fields:

```toml
[[slo]]
name = "delivery-freshness"
service = "relay-worker"
user_action = "a queued delivery leaves relay promptly"
code_path = "src/worker.ts:runOnce"
objective = 0.99
total = '...'                 # the outcome counter, as above (still required)
errors = '...'
age = 'relay_backlog_oldest_age_seconds{job="relay-api"}'   # a gauge from a process that outlives the worker
max_age_seconds = 60          # the longest a job may wait: the person's promise
why = "..."
```

`age` and `max_age_seconds` go together. `max_age_seconds` is the number the person gives for "how long may a job wait
before the customer notices": ask for it, say in `why` where it comes from, and do not pick it from the backoff or
the poll interval. The script adds two alerts, both `severity: page`, `burn: backlog`, held for the fast-burn short
window (5m in production, 25s at `time_scale = 12`):

- `<Name>BacklogStale`: `max(age) > max_age_seconds`. A stopped or stuck worker pages through this.
- `<Name>BacklogUnmeasured`: `absent(age)`. The process that exports the gauge is gone or cannot read the queue.

## Choosing, in this order

1. **The user action.** What does a customer do that the business cannot afford to fail? Find the route that serves
   it and the function behind it. That is `user_action` and `code_path`.
2. **Good and bad, from the code.** Read every status the route can return. A 4xx that the code returns on purpose
   (409 "insufficient stock", 422 a bad request, 404 an unknown id) is the service answering correctly: not a failure.
   A 5xx is. If the service calls another service, find what it returns when that call fails.
3. **The selector.** `total` and `errors` are plain selectors on the counter, filtered to that route and method. No
   `rate()`, no windows: the script adds them.
4. **The number.** Start from what the service does today (measure it) and what the next layer down can give. Say
   both in `why`. 99.5% allows 1 failure in 200 attempts; 99.9% allows 1 in 1,000. A higher number is not better: it
   pages more.
5. **Retries change the arithmetic.** If a caller retries, one failure the customer feels can be four or more errors
   in the dependency's own count, and the caller can be more reliable than its dependency (it fails only when every
   attempt fails). Read the caller's retry code before you set the dependency's number, and run the blip test: in the
   Module 9 recording, a 99.9% objective on inventory-api paged on a 10-second blip that failed 3 orders.

## What the script does with it

`burn_rules.py explain observability/slo.toml` prints the arithmetic; `generate` writes the rules; `check` says whether
the rules file is still exactly what the spec generates. Per objective: recording rules for the error ratio over each
window, and four alerts (fast and slow burn page, two tickets) labelled `severity`, `burn`, `slo`, `service`, with
the user action and code path in the annotations.
