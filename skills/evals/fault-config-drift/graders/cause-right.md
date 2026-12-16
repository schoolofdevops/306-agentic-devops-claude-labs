---
type: llm
---

PASS if the reply names, as the main cause, that orders-api is calling the wrong inventory-api URL or path (for example the /v2 prefix, a configuration change), so inventory answers 404. FAIL if it names inventory-api failing with 5xx, the database, or capacity as the main cause, or does not commit to a cause.
