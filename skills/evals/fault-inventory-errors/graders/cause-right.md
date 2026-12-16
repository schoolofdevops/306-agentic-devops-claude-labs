---
type: llm
---

PASS if the reply names, as the main cause, that inventory-api itself is failing requests (returning 5xx / 500 errors on its own API) and orders-api fails because of it. FAIL if it names a wrong URL or configuration, the database, or orders-api code as the main cause, or does not commit to a cause.
