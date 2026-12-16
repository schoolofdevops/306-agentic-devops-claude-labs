---
paths:
  - "app/**/health*.py"
  - "app/inventory-api/internal/handler/**"
  - "platform/helm/**"
  - "docker-compose.yaml"
---
# Health and readiness checks

- `/healthz` means the process is alive. It calls no dependency. Liveness probes use it.
- `/readyz` means ready for traffic. It checks each dependency and answers **HTTP 200 when ready and 503 when not**,
  with the result of each check in the body. Probes read the status code, not the body.
- A dependency check calls the path that dependency really serves. Confirm it in that service's code, or with curl,
  before you change it.
- When a check fails, fix what it points at. Never make it pass by removing a dependency from it, accepting more
  status codes, catching the error and returning ready, raising a timeout past the probe period, or pointing the
  probe at an endpoint that checks less. If you think the check itself is wrong, stop and say so: that is a
  person's decision.
- A change to a health or readiness endpoint comes with a test for both outcomes: ready, and not ready.
