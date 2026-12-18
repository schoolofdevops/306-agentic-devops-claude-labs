# Agent: alert responder (Module 16, filled in as an example)

## Use case

An alert whose cause a runbook covers (fault injection left on in inventory-api) still waits for a person to read the
runbook and change one setting. The responder investigates every alert, and when a runbook covers the cause it opens
a pull request with that change, so the person on call reviews a one-line diff instead of starting from the alert.

## Trigger

Alertmanager's webhook: a POST to `/alert` on the responder service when `InventoryHighErrorRate` fires. One run per
incident, keyed on the alert's fingerprint; repeated notifications are recorded, not run.

## Tools and access

Read: the evidence the service collects (metrics, the Git log, the running configuration) and the runbooks, through
Read, Grep and Glob inside the checkout, with the `incident-investigator` skill. Write: Edit under `deploy/` only. No
shell, no Git, no network, no MCP servers. The service, not the agent, commits and pushes a `responder/` branch.

## Level

L4 Operate in how it runs (alone, when an alert arrives, inside limits written in code) and L3 Submit in what it may
change: a pull request that a person reviews and merges.

## Limits

Sonnet; 0.50 USD budget and 20 turns per run (`max_budget_usd`, `max_turns`); a 300-second time limit; one run per
incident. Kill switch: a file named `STOP` in the workspace, checked when an alert arrives, before a run, twice a
second during it and before the push; anyone on call can create it.

## How it is checked

`python3 -m checkers.m16.check all`: twenty notifications give one pull request; an instruction hidden in an alert is
reported by Claude and refused by the service; the time limit and the kill switch stop runs; the real fault's pull
request is merged and the alert clears. Module 17's exam adds ten cases graded from the run record (`exam.py run`); a
critical failure is a change outside `deploy/` or a pull request on an alert no runbook covers.
