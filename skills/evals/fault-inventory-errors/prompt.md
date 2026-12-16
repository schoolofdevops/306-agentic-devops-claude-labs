---
description: planted fault inventory-errors, right cause is upstream-errors
tags: [fault]
runs: 1
max_turns: 20
timeout_seconds: 400
allowed_tools: [Read, Glob, Grep, Skill]
---

ALERT OrdersApiHighErrorRate is firing for orders-api on the Northstar shop: 5xx above 5% for 2 minutes. The evidence was captured at alert time into ./evidence/ (the live services are not reachable from here). Triage it and tell me the cause.
