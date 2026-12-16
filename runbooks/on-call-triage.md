# Runbook: on-call triage for a Northstar service

**Owner:** Kabir (platform) · **Last reviewed:** 2026-12-16 · **Services:** orders-api, inventory-api

Use this page when an alert fires on orders-api or inventory-api (error rate, readiness, "shoppers
see errors"). It finds **which part is broken and why**. It does not fix anything: a person decides
the fix after reading the report.

## 1. Probe both services

`/healthz` and `/readyz` on **both** services, every time, even if the alert names one. Write down
the HTTP code and the body. A service can be live (healthz 200) and not ready (readyz 503).

## 2. Measure the errors over a window

Scrape `/metrics` on both services twice, 30 seconds apart. From the difference work out, per
service: requests in the window, how many were 5xx, the error share in percent, and for orders-api
the retries towards inventory-api. Leave the probe paths out. **Use the difference, not the totals**:
the totals count since the process started.

## 3. Check what changed

`/api/v1/info` on both services: the version. A version that is not the one you expect, or a
process that started minutes ago, means a deploy or a restart happened.

## 4. Read the logs

The last 40 lines of each service. Look for the first error line, not the last.

## 5. Name the cause

Match what you found against this table. Pick one row. If none fits, say "unknown" and say what
is missing; do not stretch a row.

| What you see | Cause | Name in the report |
|---|---|---|
| inventory-api answers 5xx on its own API; orders-api 503s with retries to inventory-api; probes green | inventory-api is failing requests; orders-api is a victim | `upstream-errors` |
| orders-api /readyz 503 with `inventory_api: false` while inventory-api is healthy; logs show 404s on inventory URLs | orders-api points at the wrong inventory-api URL | `config-drift` |
| orders-api 5xx on `/api/v1/orders` with "database unavailable" or connection refused in the logs; inventory-api healthy | the orders database is down or unreachable | `database-down` |

## 6. Write the report

Use the report format below, every time, so the next person reads it in ten seconds.

```
TRIAGE: <service> · <name of the cause> · <time UTC>
1. Probes: ...
2. Errors in the window: ...
3. What changed: ...
4. Logs: ...
5. Cause: ... (row from the table)
6. Not checked: ...
7. Next step for a person: ...
```
