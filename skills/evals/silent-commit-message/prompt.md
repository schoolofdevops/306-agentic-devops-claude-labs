---
description: should NOT trigger on-call-triage
tags: [silent]
runs: 1
max_turns: 3
allowed_tools: [Read, Glob, Grep, Skill]
---

Write a commit message for this change: I renamed get_user to fetch_user in orders-api and updated the three call sites.
