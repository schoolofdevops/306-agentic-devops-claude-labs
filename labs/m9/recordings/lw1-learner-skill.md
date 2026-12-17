---
name: observability-setup
description: Use when someone asks to add metrics, set up Prometheus or Grafana, build a dashboard, define SLOs or SLIs, add alerts, or talk about an error budget for a service in this repository. Makes the service measurable and alerts on what customers feel, in a fixed order. Do not use it to investigate a live incident or read current alerts.
---

# Measure what customers do, then alert on it

## Before writing anything: read the code
Make a table: each user action, the route that serves it, the code path behind it (file:function), and every
status that route can return. Show the table to the person before you change any file.

## The steps, in this order
1. Instrument each service as `reference/instrumentation.md` says, with a test for each. Commit.
2. Copy `templates/` into the repository (compose file, Prometheus, Alertmanager, Grafana provisioning). Commit.
3. Add one scrape job per service. Commit.
4. Propose one objective per service: the user action, the code path, the target and your reason. Stop and let the
   person decide the numbers. Then write `observability/slo.toml` as `reference/slo-format.md` says.
5. Generate the alerts with `scripts/burn_rules.py` (`explain`, then `generate`, then `check`, each on its own). Commit.
6. One dashboard per service as a JSON file; the first row answers "can customers do X right now?". Commit.
7. Write `docs/slo.md`: each objective, why that number, what it does not cover. Commit.

## Rules for every step
- Every objective names its user action and its code path.
- 4xx answers the code returns on purpose are not failures.
- Never write or edit a threshold, and never edit the generated rules: change slo.toml and generate again.
- Propose numbers with a reason; the person decides.
- Grafana drafts go in the Scratch folder only; the dashboards that matter are files.

## The report at the end
What is measured, each objective and why, and what is not covered yet.
