# Service level objectives

The objectives live in `observability/slo.toml`. The alerts in `observability/prometheus/rules/slo.yml` are generated
from it by `burn_rules.py` and are never edited by hand. To change an alert, change the objective and generate again.

**Lab note.** `time_scale = 12`: every alert window is 12 times shorter than in production (the 1h fast-burn window is
5m, the 6h window is 30m), so a lab can trigger them. Production uses `time_scale = 1`. The dashboards' budget panel
uses the shortened period too (60h in place of 30 days).

Both numbers below were **proposed by the agent from the code and decided by the owner**. They were not derived from
measurements. In the 30 minutes before they were written, the lab saw about 23 orders and 73 stock reads, with no
failures: a sample too small to support or contradict either number.

## place-order

- **User action:** a customer places an order (`POST /api/v1/orders`).
- **Code path:** `orders-api/src/routes.py:create_order`. It reads stock from inventory-api, reserves it, then inserts the order into Postgres.
- **SLI:** the share of `POST /api/v1/orders` responses that are not 5xx. 409 (insufficient stock) and 422 (bad input) count as good, because the service answered correctly.
- **Objective:** 99.5% over 30 days, which allows 1 failed order in 200.
- **Why:** orders are where revenue is made. It is stricter than `stock-read` (99%) on purpose: orders-api retries each failed read up to 3 times, so an order fails only when 4 reads in a row fail.
- **What a failure looks like:** the customer's order is refused with a 503 ("inventory service unavailable"), or with a 500 if the database fails. When inventory-api is down, orders-api retries each call 3 times (1s, 2s, 4s) with a 5s timeout, so the customer waits up to about 20 seconds before the 503.
- **Does not cover:**
  - **Latency.** A slow order that eventually succeeds counts as good.
  - **Wrong answers.** An order recorded with the wrong data, or any failure that returns 2xx.
  - **Correct refusals.** 409 and 422 are not failures here, so a spike of "insufficient stock" does not page.
  - **Other routes.** Browsing, order lookup, receipts and shipping quotes are not measured.

## stock-read

- **User action:** a customer sees whether a product is in stock, and every order starts with this read (`GET /api/v1/products/{id}`).
- **Code path:** `inventory-api/internal/handler/handler.go:New` (the product handler registered for that route).
- **SLI:** the share of `GET /api/v1/products/{id}` responses that are not 5xx. 404 (unknown product) counts as good.
- **Objective:** 99% over 30 days, which allows 1 failed read in 100.
- **Why:** first proposed at 99.9%. The blip test paged at 99.9%: a 10-second inventory outage failed 20 customer reads and 3 orders, but orders-api's retries turned it into about 98 inventory errors (5-minute error ratio 8.5% against a 1.44% threshold). At 99% the fast-burn threshold is 14.4%: quiet on the blip, still paging on the 70% fault. Retries are also why this read may be looser than `place-order`.
- **What a failure looks like:** the customer sees no stock information, and orders-api fails the order with a 503 after its retries. Faults injected through `/admin/faults` return 500 and count as failures.
- **Does not cover:**
  - **Latency.** A slow read counts as good.
  - **Stale or wrong stock.** A 200 that carries the wrong number is not detected.
  - **Reserving stock.** `POST /api/v1/products/{id}/reserve`, the other call an order makes, has no objective yet.
  - **Listing products.** `GET /api/v1/products` has no objective yet.

## place-order-fast

- **User action:** a customer places an order and gets the answer within 5 seconds (`POST /api/v1/orders`).
- **Code path:** `orders-api/src/routes.py:create_order`.
- **SLI:** orders answered within 5 s (the histogram bucket `le="5.0"`) out of all orders.
- **Objective:** 99% over 30 days.
- **Why:** customers who wait leave. 2.5 s was tried first and paged with no fault on a busy laptop (orders took up to 1.7 s); 5 s is the next exported bucket boundary and still catches an inventory that answers seconds late.
- **Does not cover:** errors (`place-order` does), or the time before the request reaches orders-api.
