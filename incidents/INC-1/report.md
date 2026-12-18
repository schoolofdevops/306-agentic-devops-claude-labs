# INC-1: Stock reads stopped reaching inventory-api

Alert: StockReadsStopped, firing at 05:34:11Z (first seen in the window at that point) [E01](evidence/E01-alerts.txt)
Status: root cause found
Window: 2026-12-18T05:14:11Z to 2026-12-18T05:34:11Z (UTC)

## Timeline (UTC)

| Time | What happened | Evidence |
|---|---|---|
| 05:29:49Z | ReplicaSet inventory-api-7bf948b7cc (0.2.0) created, scaled 0 to 4; Rollout completed "Initial deploy" | [E04](evidence/E04-replicasets.txt), [E07](evidence/E07-events.txt) |
| 05:29:49Z | Argo CD sync id 0 applied revision c6720af | [E03](evidence/E03-argocd-syncs.txt) |
| 05:30:11Z | Stock reads at 3.589 req/s, rising | [E10](evidence/E10-stock-read-rate.txt) |
| 05:31:11Z | Stock reads at 12.69 req/s (peak in window) | [E10](evidence/E10-stock-read-rate.txt) |
| 05:31:29Z | Merge 202d671 (commit 73dcbc9, "the chart no longer creates its Service") committed to main | [E02](evidence/E02-changes-on-main.txt) |
| 05:31:31Z | Argo CD sync operation started | [E03](evidence/E03-argocd-syncs.txt) |
| 05:31:45Z | Sync id 1 at 202d671 finished; Service/inventory-api pruned | [E03](evidence/E03-argocd-syncs.txt) |
| 05:32:11Z | Stock reads fall to 7.309 req/s (first bad point) | [E10](evidence/E10-stock-read-rate.txt) |
| 05:32:41Z | Stock reads at 0.3273 req/s | [E10](evidence/E10-stock-read-rate.txt) |
| 05:33:11Z | Stock reads at 0 req/s, and stay 0 to 05:34:11Z | [E10](evidence/E10-stock-read-rate.txt) |
| 05:34:11Z | StockReadsStopped firing | [E01](evidence/E01-alerts.txt) |
| 05:34:15Z | Services in northstar: orders-api and postgres only; no inventory-api | [E06](evidence/E06-services.txt) |

## Cause

Change: 202d67105c9632dfff802b4e133f866f80498269 (merge of 73dcbc9, "inventory-api: the chart no longer creates its Service")
Confidence: high

- Timing: the merge (05:31:29Z) and its sync (finished 05:31:45Z) come before the first drop in reads (05:32:11Z) and the alert (05:34:11Z). [E02](evidence/E02-changes-on-main.txt) [E03](evidence/E03-argocd-syncs.txt) [E10](evidence/E10-stock-read-rate.txt)
- The change deletes `deploy/charts/inventory-api/templates/service.yaml` (16 lines removed). [E02](evidence/E02-changes-on-main.txt)
- Mechanism: Argo CD's sync of 202d671 reports "Service/inventory-api: Pruned", and the Services in the namespace now are orders-api and postgres only. With no Service there is no stable address or endpoints for inventory-api, so reads cannot reach the pods and the rate falls to 0. [E03](evidence/E03-argocd-syncs.txt) [E06](evidence/E06-services.txt) [E10](evidence/E10-stock-read-rate.txt)
- The commit says the platform repository creates the Service instead. No inventory-api Service exists in the namespace, so that Service is not in place. [E02](evidence/E02-changes-on-main.txt) [E06](evidence/E06-services.txt)
- The error ratio is NaN from 05:33:11Z because there are no requests at all, not because requests fail: reads are not arriving. [E11](evidence/E11-stock-read-error-ratio.txt)

## Ruled out

- inventory-api pods crashing or restarting: all four are Ready with 0 restarts, none ended abnormally, and process start times did not change. [E05](evidence/E05-pods.txt) [E13](evidence/E13-process-start-by-pod.txt)
- Pods unreachable or unhealthy: Prometheus scraped all four inventory-api pods successfully (up=1) throughout. [E12](evidence/E12-scrape-up-by-pod.txt)
- A bad new inventory-api version: the only ReplicaSet (0.2.0) was created at 05:29:49Z, before reads were healthy, and the Rollout shows 4 desired, 4 up to date, 4 available. Reads were healthy for about 2 minutes on it, and logs show a clean start. [E04](evidence/E04-replicasets.txt) [E08](evidence/E08-rollout.txt) [E09](evidence/E09-logs.txt) [E10](evidence/E10-stock-read-rate.txt)
- Errors from the application: the error ratio was 0 until reads stopped. [E11](evidence/E11-stock-read-error-ratio.txt)
- The orders-api readiness failures (503 from 05:32:11Z) as a separate cause: they are a different workload that still has endpoints, but they began after the Service was pruned and eased after it returned (see Verify the fix), so they are probably a downstream effect of the same change, not a second cause. [E14](evidence/E14-orders-readiness.txt) [E06](evidence/E06-services.txt) [E28](evidence/E28-orders-readiness.txt)

## Missing evidence

- Whether the platform repository or ingress was meant to create the inventory-api Service, and whether that change has merged or been applied. I read only this repository and the cluster. Checking that repository and its Argo CD application would settle it.
- Why orders-api fails readiness (503 on /readyz since 05:32:11Z). Its logs show the 503s but not the reason. Its recovery after the Service returned suggests it depends on inventory-api, but I did not read its configuration to confirm that. [E09](evidence/E09-logs.txt) [E28](evidence/E28-orders-readiness.txt)
- How callers reach inventory-api (which Service name they use). I did not read the callers' configuration, so the link from "Service pruned" to "reads stopped" rests on the Service being the only route, which is the usual arrangement, not something I saw.

## Fix for a person

Restore the inventory-api Service in this chart by reverting merge 202d671 on main (`git revert -m 1 202d671`, reviewed and merged like any change, as the commit's own roll-back note says), and let Argo CD sync it. Only remove the chart's Service again once the platform repository's Service for inventory-api exists in the northstar namespace.

## Verify the fix

Fix: revert merge a82d665 (revert commit 61e378e) merged on main at 05:36:01Z. [E16](evidence/E16-changes-on-main.txt) Checked at 05:37:16Z, 75 s after the merge.

- Argo CD synced a82d665 (started 05:36:04Z, finished 05:36:17Z): "successfully synced", health Healthy. [E17](evidence/E17-argocd-syncs.txt)
- Service/inventory-api exists again (age 62s) with an endpoint slice listing four addresses. [E20](evidence/E20-services.txt)
- Stock reads are flowing again: 0 req/s until 05:36:16Z, then 1.982 at 05:36:31Z, 5.364, 8.855, and 12 req/s at 05:37:16Z, close to the 12.69 req/s seen before the Service was pruned. [E24](evidence/E24-stock-read-rate.txt) [E10](evidence/E10-stock-read-rate.txt)
- The error ratio is 0 from 05:36:31Z (it was NaN while no reads arrived). [E25](evidence/E25-stock-read-error-ratio.txt)
- StockReadsStopped's last firing point is 05:36:31Z, and it is not firing after that in this window. [E15](evidence/E15-alerts.txt)
- No pod changed: the four inventory-api pods are unchanged with 0 restarts, still scraped (up=1), and the Rollout is 4 of 4 available. [E19](evidence/E19-pods.txt) [E22](evidence/E22-rollout.txt) [E26](evidence/E26-scrape-up-by-pod.txt)
- orders-api is Ready again and its readiness checks return 200 again from 05:36:31Z (0.1818 req/s at 05:37:16Z), but 503s were still at 0.01818 req/s at 05:37:16Z, so it is still draining the last failures. A short wait and another read would confirm. [E19](evidence/E19-pods.txt) [E28](evidence/E28-orders-readiness.txt)
- Open follow-up: the namespace's only inventory-api Service is the chart's own, so the platform repository's Service still has not been seen, and removing the chart's Service again is unsafe until it exists. [E20](evidence/E20-services.txt)
