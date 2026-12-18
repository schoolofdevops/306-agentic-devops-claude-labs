# INC-2: inventory-api 0.5.0 containers keep restarting (OOMKilled)

Alert: InventoryApiRestarted, firing from 05:48:31Z [E01](evidence/E01-alerts.txt)
Status: root cause found
Window: 2026-12-18T05:29:01Z to 2026-12-18T05:49:01Z (UTC)

## Timeline (UTC)

| Time | What happened | Evidence |
|---|---|---|
| 05:36:01Z | Merge a82d665 (revert of INC-1) committed; Service returns, stock reads recover | [E02](evidence/E02-changes-on-main.txt), [E10](evidence/E10-stock-read-rate.txt) |
| 05:42:44Z | Commit e8e86e9 (Meera): inventory-api image tag 0.2.0 to 0.5.0, "stock lookups served from an in-memory cache" | [E02](evidence/E02-changes-on-main.txt) |
| 05:42:45Z | Merge 038bc54 (release-0.5.0) committed to main | [E02](evidence/E02-changes-on-main.txt) |
| 05:42:58Z | Argo CD sync id 3 at 038bc54 finished; ReplicaSet inventory-api-6f774788d8 (0.5.0) created | [E03](evidence/E03-argocd-syncs.txt), [E04](evidence/E04-replicasets.txt) |
| 05:43:29Z | Canary analysis starts (canary-traffic, canary-error-ratio) | [E07](evidence/E07-events.txt) |
| 05:44:14Z | Analysis Successful; rollout scales 0.5.0 up | [E07](evidence/E07-events.txt) |
| 05:44:22Z | Rollout completed: 4 pods on 0.5.0, 0.2.0 ReplicaSet at 0 | [E07](evidence/E07-events.txt), [E08](evidence/E08-rollout.txt) |
| 05:43:43Z to 05:47:28Z | Pod k2xmb (0.5.0) memory 21.2Mi to 59.9Mi, rising at every point | [E16](evidence/E16-process-memory.txt) |
| 05:44:28Z to 05:48:58Z | Pods sqjst, wl9b5, r2nnl (0.5.0) rise from about 11Mi to 61.6Mi, 63.0Mi, 61.9Mi | [E16](evidence/E16-process-memory.txt) |
| 05:48:09Z | Pod k2xmb container ended OOMKilled, exit 137; readiness probe failed with connection reset | [E05](evidence/E05-pods.txt), [E07](evidence/E07-events.txt) |
| 05:48:09Z | k2xmb process start time changes from 05:42:58Z to 05:48:09Z | [E13](evidence/E13-process-start-by-pod.txt) |
| 05:48:31Z | InventoryApiRestarted firing for k2xmb | [E01](evidence/E01-alerts.txt) |
| 05:49:43Z | wl9b5 memory 63.0Mi to 9.8Mi, r2nnl 61.9Mi to 11.9Mi (memory reset, consistent with restarts) | [E16](evidence/E16-process-memory.txt) |

## Cause

Change: 038bc54403480053a4c87cb5c187b2697b9ce715 (merge of e8e86e9, "Release inventory-api 0.5.0: stock lookups served from an in-memory cache")
Confidence: high

- Timing: the merge (05:42:45Z) and sync (05:42:58Z) come before the first 0.5.0 pod's memory climb and its OOMKill (05:48:09Z). [E02](evidence/E02-changes-on-main.txt) [E03](evidence/E03-argocd-syncs.txt) [E05](evidence/E05-pods.txt)
- The only change in the commit is the image tag 0.2.0 to 0.5.0 in values-dev.yaml. [E02](evidence/E02-changes-on-main.txt) [E04](evidence/E04-replicasets.txt)
- Mechanism: every 0.5.0 pod's memory climbs steadily (about 10Mi to over 60Mi in 4.5 minutes) toward the 64Mi limit. The 0.2.0 pods over the same period stayed between about 11Mi and 19Mi. [E16](evidence/E16-process-memory.txt) [E17](evidence/E17-memory-limit.txt)
- By version, the highest 0.5.0 value rises at every point from 18.9Mi (05:43:31Z) to 66.4Mi (05:48:01Z), while the highest 0.2.0 value stays between 10.7Mi and 19.4Mi from 05:30:01Z to 05:44:31Z. Growth is on one version only. [E18](evidence/E18-memory-by-version.txt)
- k2xmb reached 59.9Mi at 05:47:28Z and was OOMKilled at 05:48:09Z with limit 64Mi; the other three 0.5.0 pods reached 61 to 63Mi and their memory dropped at 05:49:43Z, so they are restarting too. [E05](evidence/E05-pods.txt) [E16](evidence/E16-process-memory.txt)
- Why the canary did not stop it: the analysis judges only error ratio and traffic, and completed at 05:44:14Z, about 1.5 minutes after the canary started, before memory neared the limit. [E07](evidence/E07-events.txt) [E08](evidence/E08-rollout.txt)
- Consistent with the release note (in-memory cache that grows without a bound), but the code was not read, so the unbounded cache itself is inferred. [E02](evidence/E02-changes-on-main.txt)

## Ruled out

- INC-1 Service removal: reverted at 05:36:01Z, the Service exists and has 4 endpoints, and stock reads were back to about 12 req/s with 0 errors before the 0.5.0 release. [E06](evidence/E06-services.txt) [E10](evidence/E10-stock-read-rate.txt) [E11](evidence/E11-stock-read-error-ratio.txt)
- A traffic surge: stock reads were steady between 12.35 and 12.76 req/s from 05:37:31Z to 05:49:01Z, with no step up when memory began to climb, and 0.2.0 pods under the same traffic stayed flat. [E10](evidence/E10-stock-read-rate.txt) [E18](evidence/E18-memory-by-version.txt)
- A node or platform fault: only 0.5.0 pods were killed; orders-api and postgres show 0 restarts. [E05](evidence/E05-pods.txt)
- A crash in the application: the previous container's log shows a normal start and no error before it ended; the end reason is OOMKilled, not an error exit. [E09](evidence/E09-logs.txt) [E05](evidence/E05-pods.txt)

## Missing evidence

- The 0.5.0 source: not read here. It would confirm that the cache has no size limit or expiry.
- E18 shows 0.5.0 at 66.4Mi at 05:48:01Z, above the 64Mi limit [E17](evidence/E17-memory-limit.txt). The metric is the app's resident memory, not the cgroup figure the kernel kills on, so the two are not the same number; cAdvisor data would settle it.
- Container memory metrics (cAdvisor) returned no data [E15](evidence/E15-memory-by-pod.txt); resident memory from the app's own metrics was used instead [E16](evidence/E16-process-memory.txt).
- Customer impact: stock reads stayed at 12.47 to 12.76 req/s [E10](evidence/E10-stock-read-rate.txt) with 0 errors to 05:49:01Z [E11](evidence/E11-stock-read-error-ratio.txt), so restarts have not yet cost reads; that can change as all four pods hit the limit at once.
- The orders-api-migrate-jw7qw pod shows Ready false in [E05](evidence/E05-pods.txt); its Job completed at 05:42:53Z [E07](evidence/E07-events.txt), so it was not examined further.

## Fix for a person

Revert the release: `git revert -m 1 038bc54403480053a4c87cb5c187b2697b9ce715` on main, reviewed and merged, so Argo CD rolls inventory-api back to 0.2.0 (the release note names this rollback). Then have the inventory team bound the 0.5.0 cache (maximum entries or expiry) and add a memory check to the canary analysis before it is released again. Raising the 64Mi limit would only delay the kill.

## Verify the fix

(Empty until a person has made the fix; then collect again with `--since 5m` and show memory flat and no new restarts.)
