---
name: observability-setup
description: Sets up monitoring.
---

# Measure what customers do, then alert on it

First draft. Module 9 turns it into a skill that instruments a service, chooses its objectives from the code and
alerts on them the same way every time. `reference/`, `templates/` and `scripts/burn_rules.py` are finished. What is
still to do:

- [ ] **description**: what the skill does *and* when to use it, in the words people use ("add metrics", "set up
      Prometheus", "a dashboard", "SLOs", "alerts", "error budget"). And when **not** to use it: reading a live
      incident is not this skill's job.
- [ ] **read the code first**: before anything is written, a table of the user actions, the route that serves each,
      and the code path (file:function) behind it.
- [ ] **the steps, in order**: instrument (reference/instrumentation.md, with a test), copy the templates, one scrape
      job per service, the objectives in `observability/slo.toml` (reference/slo-format.md), the alerts from
      `scripts/burn_rules.py`, a dashboard per service as code, `docs/slo.md`.
- [ ] **the rules every step follows**: every objective names its user action and code path; 4xx answers the code
      returns on purpose are not failures; no threshold is written by hand; the generated rules are never edited;
      Grafana drafts go in the Scratch folder only; the dashboard's first row answers "can customers do X?".
- [ ] **the report** at the end: what is measured, each objective and why, what is not covered yet.
