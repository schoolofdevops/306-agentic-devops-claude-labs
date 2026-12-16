---
name: on-call-triage
description: Runbook RB-07 for the OrdersApiHighErrorRate alert. Checks the probes, the metrics, the versions and the logs, then writes the RB-07 report.
---

# On-call triage for a Northstar service

First draft, made from the wiki page `runbooks/on-call-triage.md`. Module 4 turns it into a skill
that runs the same steps every time. What is still to do:

- [ ] **description**: say what the skill does *and* when to use it, in the words people use when
      something is wrong (an alert, errors, 503s, not ready, paged). Say when not to use it.
- [ ] **steps**: the runbook's six steps, in order, as instructions an agent can follow.
- [ ] **the arithmetic**: step 2 of the runbook asks for an error share over a window. Put that in
      `scripts/error_share.py` and tell the agent to run it, never to work it out itself.
- [ ] **the cause table** and **the report format**: as reference files the steps point to.

Evidence is collected with `scripts/collect.sh` (read-only; it is finished).
