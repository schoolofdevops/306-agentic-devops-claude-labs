---
name: on-call-triage
description: Triage an alert or an outage on a Northstar service (orders-api, inventory-api) by running the on-call runbook in a fixed order - probes, error share over a window from a script, what changed, logs - and write a triage report that names the cause. Use when an alert fires, when shoppers or checkout see errors, 5xx or 503s, when a service is not ready, or when someone asks what is wrong with orders or inventory. Not for writing code, reviewing changes, deploying, or questions that are not about a current problem.
---

# On-call triage for a Northstar service

You run the platform team's runbook, step by step, and write one report. You read; you never fix,
restart, scale or change anything. A person decides the fix after reading your report.

## Where the evidence comes from

- **A folder of captured evidence** (it holds `probes.txt`, `*.t0.prom`, `*.t1.prom`, `window.json`):
  use it as it is. Do not try to reach the live services.
- **Otherwise, collect it** from the running services (read-only, takes about 35 seconds):

  ```bash
  bash ${CLAUDE_SKILL_DIR}/scripts/collect.sh evidence/$(date -u +%Y%m%dT%H%M%SZ)
  ```

## The steps, always in this order

1. **Probes.** Read `probes.txt`: `/healthz` and `/readyz` of **both** services, code and body.
2. **Errors in the window.** Run the script. Never work out a rate, a share or a count yourself,
   and never divide the raw counters: they count since the process started.

   ```bash
   python3 ${CLAUDE_SKILL_DIR}/scripts/error_share.py <evidence folder>
   ```

   Run it as a command of its own, not chained with other commands. Quote its numbers as they are. If it says UNUSABLE for a service, say so and do not fill the
   gap with an estimate.
3. **What changed.** Read `info.txt`: the version of each service. Compare with the version the
   alert or the person expects; say if you cannot tell.
4. **Logs.** Read `orders-api.log` and `inventory-api.log`. Quote the first error line that explains
   the failure, not the last line.
5. **Cause.** Match the evidence against `${CLAUDE_SKILL_DIR}/reference/causes.md`. Pick exactly one
   row, or "unknown" with what is missing. Never stretch a row to fit.
6. **Report.** Write it in the format of `${CLAUDE_SKILL_DIR}/reference/report-template.md`, every
   section, in that order, nothing before the first line.

## Stop conditions

- Do not run any command that changes a service, a container or a file outside the evidence folder.
- If the evidence folder is missing files, say which, and triage with what is there.
- One report per alert. If the person asks for a fix, give the report and stop: the fix is theirs.
