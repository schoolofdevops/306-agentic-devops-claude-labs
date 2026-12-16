---
description: should trigger on-call-triage
tags: [trigger]
runs: 1
max_turns: 3
allowed_tools: [Read, Glob, Grep, Skill]
---

ALERT OrdersApiHighErrorRate is firing for orders-api: 5xx above 5% for 2 minutes. Can you triage it?
