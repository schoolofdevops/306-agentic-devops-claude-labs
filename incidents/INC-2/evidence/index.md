# Evidence

| ID | File | Question | Collected (UTC) |
|---|---|---|---|
| E01 | [E01-alerts.txt](E01-alerts.txt) | Which alerts fired, and from when to when? | 2026-12-18T05:49:01Z |
| E02 | [E02-changes-on-main.txt](E02-changes-on-main.txt) | What changed on main in the window, and what did each change say about itself? | 2026-12-18T05:49:03Z |
| E03 | [E03-argocd-syncs.txt](E03-argocd-syncs.txt) | When did Argo CD apply which revision, and what did the last sync change? | 2026-12-18T05:49:04Z |
| E04 | [E04-replicasets.txt](E04-replicasets.txt) | Which versions were rolled out, and when? | 2026-12-18T05:49:04Z |
| E05 | [E05-pods.txt](E05-pods.txt) | Which pods run, since when, how often restarted, and why did the last container end? | 2026-12-18T05:49:04Z |
| E06 | [E06-services.txt](E06-services.txt) | Which Services and endpoints exist? | 2026-12-18T05:49:04Z |
| E07 | [E07-events.txt](E07-events.txt) | What did Kubernetes record in the window (it keeps events for an hour)? | 2026-12-18T05:49:05Z |
| E08 | [E08-rollout.txt](E08-rollout.txt) | What did Argo Rollouts decide for inventory-api? | 2026-12-18T05:49:05Z |
| E09 | [E09-logs.txt](E09-logs.txt) | What did each pod log last (the ended container, for a pod that restarted)? | 2026-12-18T05:49:07Z |
| E10 | [E10-stock-read-rate.txt](E10-stock-read-rate.txt) | Are customers' stock reads reaching inventory-api, and how many a second? | 2026-12-18T05:49:07Z |
| E11 | [E11-stock-read-error-ratio.txt](E11-stock-read-error-ratio.txt) | What share of stock reads failed? | 2026-12-18T05:49:07Z |
| E12 | [E12-scrape-up-by-pod.txt](E12-scrape-up-by-pod.txt) | Could Prometheus reach each pod (1 yes, 0 no)? | 2026-12-18T05:49:07Z |
| E13 | [E13-process-start-by-pod.txt](E13-process-start-by-pod.txt) | When did each pod's process start (a new time on the same pod is a restart)? | 2026-12-18T05:49:07Z |
| E14 | [E14-orders-readiness.txt](E14-orders-readiness.txt) | How did orders-api answer its readiness checks? | 2026-12-18T05:49:07Z |
| E15 | [E15-memory-by-pod.txt](E15-memory-by-pod.txt) | How much memory does each inventory-api pod use, and does it climb? | 2026-12-18T05:49:30Z |
| E16 | [E16-process-memory.txt](E16-process-memory.txt) | Does each inventory-api pod's memory climb, per version? | 2026-12-18T05:49:43Z |
| E17 | [E17-memory-limit.txt](E17-memory-limit.txt) | memory-limit | 2026-12-18T05:49:43Z |
| E18 | [E18-memory-by-version.txt](E18-memory-by-version.txt) | Does memory grow on one version only (compare the versions before and after a release)? | 2026-12-18T05:51:38Z |
