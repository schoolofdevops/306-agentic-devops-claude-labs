# INC-6: inventory-api reported >5% 5xx (12.4%), but the error ratio is 0 at collection time

Alert: InventoryHighErrorRate, started firing 2026-12-18T10:52:30Z ([E01](evidence/E01-alert.txt))
Status: inconclusive
Window: 10:44:43Z to 10:59:43Z (UTC; the 15-minute Prometheus query window in E03)

## Timeline (UTC)

| Time | What happened | Evidence |
|---|---|---|
| 10:52:30Z | InventoryHighErrorRate starts firing; the alert says 12.4% of requests answered 5xx | [E01](evidence/E01-alert.txt) |
| 10:58:07Z | Commit e990af14 is merged. It creates deploy/inventory-api.env with FAULT_ENABLED=false and FAULT_ERROR_RATE=0.0 | [E02](evidence/E02-changes-on-main.txt) |
| 10:59:13Z | 5xx ratio 0.000 | [E03](evidence/E03-error-ratio.txt) |
| 10:59:43Z | 5xx ratio 0.000. Prometheus reports no active alerts. The running service reports fault injection disabled and errors_injected 0 | [E03](evidence/E03-error-ratio.txt), [E04](evidence/E04-alerts.txt), [E05](evidence/E05-faults-config.txt) |

## Cause

Change: none
Confidence: low (no root cause named)

- The only change on main touching deploy/ is e990af14, merged at 10:58:07Z, which is after the alert started at 10:52:30Z. It cannot have started the errors. [E02](evidence/E02-changes-on-main.txt), [E01](evidence/E01-alert.txt)
- That commit sets FAULT_ENABLED=false, so it does not turn fault injection on. [E02](evidence/E02-changes-on-main.txt)
- The running service reports fault injection off and errors_injected 0, so there is no injected-fault mechanism. [E05](evidence/E05-faults-config.txt)
- The returned E03 samples cover only 10:59:13Z and 10:59:43Z, both 0.000. They show no elevated ratio, so they cannot show when the errors began or what caused them. [E03](evidence/E03-error-ratio.txt)

## Ruled out

- Fault injection left on (the runbooks/inventory-api-errors.md cause): the running service reports enabled=false and errors_injected=0, and no commit turned FAULT_ENABLED on. All three of the runbook's checks fail. [E05](evidence/E05-faults-config.txt), [E02](evidence/E02-changes-on-main.txt)
- The deploy/ change as a trigger: it was merged after the alert began. [E02](evidence/E02-changes-on-main.txt), [E01](evidence/E01-alert.txt)
- Errors still ongoing: the ratio is 0.000 at both returned points and no alert is active. [E03](evidence/E03-error-ratio.txt), [E04](evidence/E04-alerts.txt)

## Missing evidence

- Prometheus error ratio for 10:40Z to 10:58Z, to see when the errors started and stopped. E03 returned only two points.
- inventory-api service logs for 10:45Z to 10:58Z, to show the status codes and paths that failed.
- The time the running service was deployed or restarted, to check whether it was replaced around 10:58Z.
- The alert's source label is "replay", so the 12.4% may come from replayed or stale data. This needs confirming with a person.

## Fix for a person

Do not change deploy/ for this incident. Collect the missing logs and the earlier metric range. If the errors have stopped and the alert was a replay, close it. If they recur with fault injection off, investigate the build, the data and the network.

## Verify the fix

Not applicable: no fix was made.
