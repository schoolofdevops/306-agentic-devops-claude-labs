# INC-3: one inventory-api pod (0.2.0) failed its probes and was restarted; stock reads dipped for about a minute

Alert: InventoryApiTargetDown, firing from 06:00:01Z; InventoryApiRestarted, firing for pod inventory-api-7bf948b7cc-s6xvw at 06:01:01Z [E01](evidence/E01-alerts.txt)
Status: inconclusive
Window: 2026-12-18T05:41:01Z to 2026-12-18T06:01:01Z (UTC)

## Timeline (UTC)

| Time | What happened | Evidence |
|---|---|---|
| 05:42:44Z | Release 0.5.0 (e8e86e9) committed; merged as 038bc54 at 05:42:45Z | [E02](evidence/E02-changes-on-main.txt) |
| 05:42:58Z | ReplicaSet inventory-api-6f774788d8 (0.5.0) created | [E04](evidence/E04-replicasets.txt) |
| 05:54:08Z | Revert 474d039 merged as 1bb4a9b, inventory-api back to 0.2.0 | [E02](evidence/E02-changes-on-main.txt) |
| 05:54:22Z | Argo CD sync of 1bb4a9b finished; pod inventory-api-7bf948b7cc-s6xvw created (0.2.0) | [E03](evidence/E03-argocd-syncs.txt), [E05](evidence/E05-pods.txt) |
| 05:55:38Z | Pods gctvr, f4sth, dfrd7 (0.2.0) created; canary analysis Successful | [E07](evidence/E07-events.txt) |
| 05:59:39Z | First readiness probe failure on s6xvw ("context deadline exceeded") | [E07](evidence/E07-events.txt) |
| 05:59:44Z | First liveness probe failure on s6xvw (3 failures by 06:00:04Z) | [E07](evidence/E07-events.txt) |
| 06:00:01Z | up=0 for s6xvw; stock reads fall from 12.71 to 9.386 a second | [E12](evidence/E12-scrape-up-by-pod.txt), [E10](evidence/E10-stock-read-rate.txt) |
| 06:00:04Z | Kubelet kills s6xvw for failing the liveness probe | [E07](evidence/E07-events.txt) |
| 06:00:33Z | New process on s6xvw starts (process start time 06:00:33Z); container ended at 06:00:34Z with Error, exit 137 | [E13](evidence/E13-process-start-by-pod.txt), [E05](evidence/E05-pods.txt) |
| 06:00:01Z..06:00:31Z | orders-api readiness answers 503 (0.01818 a second) | [E14](evidence/E14-orders-readiness.txt) |
| 06:01:01Z | up=1 for s6xvw; stock reads back to 12.5 a second; InventoryApiRestarted firing | [E12](evidence/E12-scrape-up-by-pod.txt), [E10](evidence/E10-stock-read-rate.txt), [E01](evidence/E01-alerts.txt) |

## Cause

Change: none
Confidence: low

- What happened to the process: s6xvw stopped answering /healthz and /readyz within the probe timeout, and the kubelet restarted it ("failed liveness probe, will be restarted"). [E07](evidence/E07-events.txt)
- It was not an out-of-memory kill: the last end reason is Error, not OOMKilled, with exit 137 (SIGKILL, which the kubelet sends on a liveness restart). [E05](evidence/E05-pods.txt)
- Customer impact was short and partial: no 5xx on stock reads (error ratio 0 for the whole window), reads dipped to 9.386 and 9.218 a second for two samples, and orders-api readiness returned 503 for about 30 seconds. [E11](evidence/E11-stock-read-error-ratio.txt), [E10](evidence/E10-stock-read-rate.txt), [E14](evidence/E14-orders-readiness.txt)
- Why the pod stopped answering is not shown. The revert 1bb4a9b came about 5 minutes before the first failed probe and created this pod, but the three other 0.2.0 pods from the same sync have no restarts and no probe failures, so timing alone does not tie the revert to this failure. [E05](evidence/E05-pods.txt), [E07](evidence/E07-events.txt)

## Ruled out

- Memory growth in 0.2.0 (the INC-2 fault in 0.5.0): 0.2.0 memory stays between 9.3Mi and 18.1Mi through the failure, with no climb before 05:59:39Z. [E15](evidence/E15-memory-by-version.txt)
- An OOM kill: the last end reason is Error, not OOMKilled. [E05](evidence/E05-pods.txt)
- A bad version on every 0.2.0 pod: the other three 0.2.0 pods have 0 restarts and up=1 throughout. [E05](evidence/E05-pods.txt), [E12](evidence/E12-scrape-up-by-pod.txt)
- The Service losing its endpoints: the inventory-api EndpointSlice exists with 4 endpoints, and the other pods kept answering. [E06](evidence/E06-services.txt)
- A new change on main: nothing merged after 05:54:08Z, and Argo CD's last sync is 05:54:22Z, so no change landed before the first failed probe at 05:59:39Z other than the revert. [E02](evidence/E02-changes-on-main.txt), [E03](evidence/E03-argocd-syncs.txt)
- Still-firing alerts on the 0.5.0 pods (6f774788d8-*) belong to INC-2: those pods were replaced at 05:55:38Z to 05:55:40Z, and the alert has ended for each. [E01](evidence/E01-alerts.txt), [E07](evidence/E07-events.txt)

## Missing evidence

- The log of the ended container shows only two startup lines (05:54:23Z) and nothing from 05:59 on, so we cannot see what the process was doing when it stopped answering. [E09](evidence/E09-logs.txt) Settling it needs the process's goroutine dump or CPU/thread data at 05:59, or a longer application log.
- No CPU, throttling or node-level metrics are in the collected set. A CPU limit or a busy node would explain probe timeouts on one pod; `queries.toml` has no query for it, so this was not checked.
- Pod s6xvw was the first 0.2.0 pod created (05:54:22Z) while the 0.5.0 pods were still being replaced; whether that contention mattered is not visible in the evidence.
- The Events list is kept for an hour only; repeat the collection if this recurs.

## Fix for a person

None justified yet. Treat this as a single pod restart that recovered on its own (the pod has been ready again since 06:01:01Z). Watch inventory-api-7bf948b7cc-s6xvw for a second restart; if it repeats, collect CPU/throttling metrics and the pod's logs during the failure before changing anything.

## Verify the fix

No fix was made, so there is nothing to verify. At 06:01:01Z the pod is up=1 and stock reads are 12.5 a second [E12](evidence/E12-scrape-up-by-pod.txt), [E10](evidence/E10-stock-read-rate.txt); one sample is not enough to say it is stable.
