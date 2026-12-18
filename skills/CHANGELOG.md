# northstar-ops skills pack: changes

Versions before 0.10.0 are listed as COURSE-REFERENCE records them; the pack on `main` is 0.9.0.

## 0.10.0 (Module 18, the capstone; on `solution/m18` only)

The pack met a second repository, relay (an HTTP api and a queue worker with no HTTP server). Two skills were fixed
where they failed on it; both still pass Northstar's own results.

- `containerise-and-chart`
  - `policy/house.rego`: every rule covers Deployments, StatefulSets and Argo Rollouts (it selected only
    `kind == "Deployment"`, so a worker StatefulSet running as root passed 13 of 13); the readiness probe and the
    preStop pause are asked only of pods a Service selects; a new rule fails a Service that selects pods declaring no
    port. Northstar's `solution/m6` charts still pass 14 of 14.
  - `scripts/verify.sh`: a missing `helm`, `kubeconform` or `conftest` prints FAIL and exits 1 (it printed SKIP and
    exited 0, so a check that never ran read as a pass).
  - `SKILL.md`: the checklist applies to every workload kind; a section for a process that serves no traffic (no
    Service, no readiness probe or preStop pause, no port invented, drain by grace period and SIGTERM); the
    application is never changed to satisfy the checklist.
- `observability-setup`
  - `reference/instrumentation.md`: a section for queues and workers (an outcome counter per job; backlog depth and
    the age of the oldest item as gauges, exported by a process that keeps running when the worker stops; a
    metrics-only port for a process with no HTTP server).
  - `SKILL.md`: read the code for queues and workers as well as routes; a freshness objective so a stopped worker
    pages; stop the worker in the proof.
  - `scripts/burn_rules.py`: optional `age` and `max_age_seconds` on an objective generate `<Name>BacklogStale` and
    `<Name>BacklogUnmeasured` page alerts. Output for objectives without them is byte for byte the same (checked on
    Northstar's `solution/m9` rules). An age objective still needs `total` and `errors`, which duplicates burn alerts:
    a known wart.
  - `reference/slo-format.md`: the two new fields.
  - `templates/compose.observability.yaml`: no memory limits for Northstar's postgres, migrate, inventory-api and
    orders-api (copying the template into another repository broke Compose).

## Earlier

- 0.9.0 (Module 15): `security-audit`, `finops-audit`.
- 0.8.0 (Module 12): `patch-planner`.
- 0.7.0 (Module 11): `incident-investigator`.
- 0.6.0 (Module 10): `gitops-and-canary`.
- 0.5.0 (Module 9): `observability-setup` (built by the learner).
- 0.3.0 (Module 7): `terraform-house-style` with the plan review.
