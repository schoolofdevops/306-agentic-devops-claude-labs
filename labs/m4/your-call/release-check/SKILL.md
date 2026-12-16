---
name: release-check
description: Check a Northstar release (orders-api, inventory-api) and decide go or no-go. Use before a release, and after a deploy when something looks wrong - errors went up, a service is not ready, shoppers see 503s - to tell whether the new version is the problem and should be rolled back. Reports a verdict; never deploys or rolls back.
---

# Release check

A go/no-go gate for a Northstar release, from Kabir's release page.

1. Both services healthy and ready (`/healthz`, `/readyz`).
2. The versions running (`/api/v1/info`) against the version being released.
3. The orders-api tests pass (`docker compose run --rm orders-api python -m pytest -q`).
4. The working tree is clean (`git status --porcelain` prints nothing).

Report `GO` or `NO-GO` with the reason in one line, then the evidence. Read-only: never tag, push,
deploy or roll back.
