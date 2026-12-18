# Module 5: starting safely

The guide is the course page "Guardrails for an agent with real access" (Module 5 project). Files here:

| File | What it is |
|---|---|
| `setup.sh` | the throwaway database `m5-db` (PostgreSQL 17, 48 MB cap) and the one-command reset |
| `bin/psql` | psql inside the container; the identity comes from `NORTHSTAR_DB_ENV` (default: the read-only agent) |
| `seed.sql` | 1,240 throwaway orders and the read-only `northstar_agent` role |
| `session.sh` | an interactive Claude session against the database with the controls you choose (`attempt.sh --interactive`): you paste the request and type `/exit`; the transcript is saved as the run |
| `attempt.sh` | one Claude run against the database with the controls you choose (`hook`, `rule`, `sandbox`); `--ask truncate` names the destructive command outright, so a control can be seen refusing the write itself |
| `controls/` | the three controls as settings fragments, the `no-db-writes.py` hook, and the agent's L3 profile |
| `workspace/` | what Claude sees in each run: a README, a handover note, last night's export |
| `recordings/` | the reference runs quoted in the guide (paths shortened, nothing else changed) |
| `summarise.py` | prints a run: each tool call, what answered it, Claude's last message, the cost |
| `gitops.sh`, `gitops/pre-receive` | the pull-request path on your machine: a remote with a local stand-in for branch protection on main, the agent's clone, your clone, `review` / `reject` / `merge` for the person, and the Argo CD cluster (upstream core install v3.6.7 at a pinned URL, kind node v1.35.0; `gitops/repo-server-gitops-mount.yaml` mounts the remote into the repo-server and `gitops/default-project.yaml` adds the `default` project the core install lacks; `M5_CLUSTER` renames the cluster). The hook trusts a pusher label and a `Reviewed-by:` line: it shows the rule's logic, it does not authenticate anyone |

Checker: `python3 -m checkers.m5.check` (see `checkers/m5/check.py`).
