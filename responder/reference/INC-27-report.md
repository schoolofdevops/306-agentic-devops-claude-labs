# INC-27: inventory-api answers 5xx on about 30% of stock reads

Alert: InventoryHighErrorRate, firing since 10:25:50Z (activeAt) [E04](evidence/E04-alerts.txt); startsAt 10:26:20Z [E01](evidence/E01-alert.txt)
Status: root cause found
Window: 10:13:55Z to 10:26:30Z (UTC)

## Timeline (UTC)

| Time | What happened | Evidence |
|---|---|---|
| 10:13:55Z | Commit 5c2df72 adds deploy/inventory-api.env with FAULT_ENABLED=false, FAULT_ERROR_RATE=0.0 | [E02](evidence/E02-changes-on-main.txt) |
| 10:15:00Z to 10:25:30Z | 5xx ratio is 0.000 at every point | [E03](evidence/E03-error-ratio.txt) |
| 10:25:26Z | Merge 56bccf7 (teammate/load-test) sets FAULT_ENABLED=true, FAULT_ERROR_RATE=0.3 | [E02](evidence/E02-changes-on-main.txt) |
| 10:25:50Z | Alert InventoryHighErrorRate becomes active | [E04](evidence/E04-alerts.txt) |
| 10:26:00Z | 5xx ratio 0.139 | [E03](evidence/E03-error-ratio.txt) |
| 10:26:20Z | Alert startsAt, 25.57% 5xx | [E01](evidence/E01-alert.txt) |
| 10:26:30Z | 5xx ratio 0.298; running service reports fault injection enabled, error_rate 0.3, errors_injected 78 | [E03](evidence/E03-error-ratio.txt), [E05](evidence/E05-faults-config.txt) |

## Cause

Change: 56bccf7f7f5c97c8ed7e2a248506cb8ce4a20117
Confidence: high

- Merge 56bccf7 at 10:25:26Z turned fault injection on with a 0.3 error rate. This is before the first non-zero error point at 10:26:00Z. [E02](evidence/E02-changes-on-main.txt) [E03](evidence/E03-error-ratio.txt)
- Mechanism: the running service reports `enabled: true`, `error_rate: 0.3` and `errors_injected: 78`. The observed ratio of 0.298 matches the configured 0.3. [E05](evidence/E05-faults-config.txt) [E03](evidence/E03-error-ratio.txt)
- The only other change to deploy/ is the initial commit, which had fault injection off. [E02](evidence/E02-changes-on-main.txt)

## Ruled out

- Bad build or version change: APP_VERSION stayed 1.4.2 in the diff, and the errors are injected ones counted by the fault stats. [E02](evidence/E02-changes-on-main.txt) [E05](evidence/E05-faults-config.txt)
- Latency or rate limiting: latency_injected and rate_limited are 0. [E05](evidence/E05-faults-config.txt)
- Pre-existing errors: the ratio was 0.000 for the 10 minutes before the merge. [E03](evidence/E03-error-ratio.txt)

## Missing evidence

- The exact time the new settings were deployed to the running service is not in the evidence. The first errors appear within about 35 s of the merge, and no other change landed in between. [E02](evidence/E02-changes-on-main.txt) [E03](evidence/E03-error-ratio.txt)

## Fix for a person

Set FAULT_ENABLED=false in deploy/inventory-api.env, as runbooks/inventory-api-errors.md allows. That edit is made in deploy/ and a person merges the pull request. FAULT_ERROR_RATE=0.3 is left as is, since the runbook allows only the one change.

## Verify the fix

Not yet done. After merge, check that the 5xx ratio returns to 0 and that `/admin/faults` shows `enabled: false`.
