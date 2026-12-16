# Causes: match the evidence to exactly one row

Read the whole row before you pick it: every "you see" item must hold. If no row fits, the cause
is **unknown**; say which evidence is missing or contradicts the rows.

| Cause | You see | Usually not |
|---|---|---|
| **upstream-errors**: inventory-api is failing requests; orders-api is a victim | inventory-api answers 5xx on its own API paths (script: inventory-api error share high); orders-api 503s on paths that call inventory, with retries to inventory-api; all four probes 200 | a 404 from inventory (that is a wrong URL, not a failure) |
| **config-drift**: orders-api calls the wrong inventory-api URL | orders-api `/readyz` 503 with `inventory_api: false` while inventory-api `/healthz` is 200; inventory-api sees 404s on paths it does not serve (for example `/v2/...`); orders-api logs `404 Not Found` for an inventory URL; often a new orders-api version or a recent restart | 5xx on inventory-api's own paths |
| **database-down**: the orders database is down or unreachable | orders-api 5xx on `/api/v1/orders` (list and create) while `/api/v1/products` still works; orders-api logs "database unavailable" or connection refused on the database port; inventory-api healthy | orders-api `/readyz` failing: its readiness check does not test the database, so it stays 200. Say so in the report |

When two rows seem to fit, the one whose **first error line in the logs** matches wins. Quote it.
