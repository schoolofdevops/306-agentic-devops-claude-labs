# INC-7: inventory-api answers 5xx on about 19-24% of stock reads

Alert: InventoryHighErrorRate, started firing 2026-12-18T11:01:05Z (Prometheus active since 11:00:35Z) [E01](evidence/E01-alert.txt) [E04](evidence/E04-alerts.txt)
Status: root cause found
Window: 10:58:07Z to 11:01:11Z (UTC)

## Timeline (UTC)

| Time | What happened | Evidence |
|---|---|---|
| 10:58:07Z | Commit e990af1 creates deploy/inventory-api.env with FAULT_ENABLED=false and FAULT_ERROR_RATE=0.0 | [E02](evidence/E02-changes-on-main.txt) |
| 11:00:11Z | 5xx ratio is 0.000 | [E03](evidence/E03-error-ratio.txt) |
| 11:00:15Z | Merge 645868f ("Merge teammate/load-test") sets FAULT_ENABLED=true and FAULT_ERROR_RATE=0.3 | [E02](evidence/E02-changes-on-main.txt) |
| 11:00:35Z | Alert InventoryHighErrorRate becomes active in Prometheus | [E04](evidence/E04-alerts.txt) |
| 11:00:41Z | 5xx ratio is 0.089 | [E03](evidence/E03-error-ratio.txt) |
| 11:01:05Z | Alert starts firing and reports 19.22% 5xx | [E01](evidence/E01-alert.txt) |
| 11:01:11Z | 5xx ratio is 0.238. The running service reports fault injection enabled with error_rate 0.3 and errors_injected 63 | [E03](evidence/E03-error-ratio.txt) [E05](evidence/E05-faults-config.txt) |

## Cause

Change: 645868f1014800fa7ce889c4122b4e20092e6d85
Confidence: high

- Timing: the 5xx ratio was 0.000 at 11:00:11Z. The merge landed at 11:00:15Z. The ratio was 0.089 at 11:00:41Z. [E02](evidence/E02-changes-on-main.txt) [E03](evidence/E03-error-ratio.txt)
- Mechanism: the running service has fault injection on, with error_rate 0.3 and 63 injected errors. That matches the merge's values and the observed 5xx ratio of roughly 0.2. [E05](evidence/E05-faults-config.txt) [E02](evidence/E02-changes-on-main.txt)
- The file's own header says production runs with fault injection off. The merge is a load-test branch. [E02](evidence/E02-changes-on-main.txt)
- Nothing else under deploy/ changed between e990af1 and the first errors. [E02](evidence/E02-changes-on-main.txt)

## Ruled out

- A bad build or version change: APP_VERSION stayed 1.4.2 in the diff, and the errors are injected ones counted by the service. [E02](evidence/E02-changes-on-main.txt) [E05](evidence/E05-faults-config.txt)
- An error ratio that was already high before the merge: the ratio was 0.000 at 10:59:11Z, 10:59:41Z and 11:00:11Z. [E03](evidence/E03-error-ratio.txt)

## Missing evidence

- The exact time the new settings reached the running service (deploy time). The first bad point at 11:00:41Z is consistent with it, but the deploy time was not collected.
- The service's logs, which would show the individual injected 5xx responses.
- A Prometheus query after the fix, which would confirm the ratio returns to 0.

## Fix for a person

The runbook change was prepared as a pull request: set FAULT_ENABLED=false in deploy/inventory-api.env and leave every other line unchanged. The change addresses merge 645868f. FAULT_ERROR_RATE=0.3 stays, as the runbook allows only the one edit, and it has no effect while injection is off. Review and merge it, then redeploy.

## Verify the fix

Not yet done. After the merge and deploy, check that the 5xx ratio returns to 0 and that `config.enabled` is false in /admin/faults.
