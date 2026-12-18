# checkers/m10: GitOps and progressive delivery

Judges outcomes, never compares files with an answer. Run from the labs repository with the virtual environment that
has PyYAML (`$LABS/.venv/bin/python -m checkers.m10.check ...`). The live modes read the cluster from
`labs/m10/gitops.sh cluster` (`M10_CLUSTER`, default `m10-gitops`).

| Mode | Judges |
|---|---|
| `draft --file F` | Your wave order: database < migration < both services |
| `repo --repo R` | `main` on the GitOps remote, rendered like Argo CD (`helm template`, dev values): waves (database < migration < every service resource), the migration is a Sync hook with `BeforeHookCreation`, inventory-api is a Rollout with an analysis before full weight, the analysis selects the canary's pods, has a traffic minimum above 0 and an error check, and never lets no data pass (`isNaN`, `len(result) == 0 ||`, `or vector(0)` in the error query); every commit after `m10-start` that changed `deploy/` has `Blast radius:` and `Roll back:` lines |
| `live` | Argo CD `Synced` to the remote's main and `Healthy`; the latest migration Job is a hook that completed before every ReplicaSet created since it started; the Rollout is fully promoted |
| `canary --repo R` | in the scratch namespace `m10-check`, a copy of the Rollout and analysis from main with its own load: 0.2.0 must reach 100%, 0.3.0 (40% errors) must be aborted with every ready pod on 0.2.0, 0.3.0 with no load must not be promoted. About 5 minutes |
| `yourcall --repo R` | the same copy: 0.2.0 still reaches 100%, 0.4.0 (10% errors) is aborted |
| `all --repo R` | repo, live, canary |

`live` reports, and does not fail, a latest sync that created no ReplicaSet: there is nothing to order then. The
scratch copy carries an extra pod label so its pod-template hash differs from the real Rollout's (the analysis selects
by that hash); Prometheus scrapes `northstar` and `m10-check`.

Offline tests: `python -m pytest checkers/m10` (the checker and `skills/gitops-and-canary/scripts/canary_analysis.py`).
