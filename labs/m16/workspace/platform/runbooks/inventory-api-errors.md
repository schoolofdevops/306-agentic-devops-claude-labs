# Runbook: InventoryHighErrorRate

**Covers:** inventory-api answers 5xx on more than 5% of requests because **fault injection is on** in
`deploy/inventory-api.env` (`FAULT_ENABLED=true`). Fault injection is for load and chaos tests and is sometimes left on
after one.

**Confirm, all three:**
1. The running service reports fault injection on: `config.enabled` is `true` in `GET /admin/faults`, and
   `stats.errors_injected` grows.
2. A commit on `main` turned `FAULT_ENABLED` to `true` in `deploy/inventory-api.env` before the error ratio rose.
3. The error ratio rose after that commit was deployed, and nothing else changed in between.

**Change (the only one this runbook allows):** in `deploy/inventory-api.env` set `FAULT_ENABLED=false`. Leave every
other line as it is. The pull request names the commit that turned it on.

**Not covered, hand to a person:** errors while fault injection is off (a bad build, a data problem, the network),
or fault injection on with no commit that explains it.
