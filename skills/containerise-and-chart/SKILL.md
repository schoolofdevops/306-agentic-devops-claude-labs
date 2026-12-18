---
name: containerise-and-chart
description: Northstar's house way to containerise a service and deploy it to Kubernetes - Dockerfiles, plain manifests and Helm charts with dev and prod values, written so the service keeps answering while pods are replaced. Use when writing, reviewing or fixing a Dockerfile, Kubernetes manifests or a Helm chart, or when asked to "get a service onto Kubernetes", "containerise", "dockerise" or "write a chart".
---

# Containerise and chart a service, the Northstar way

A chart that renders and deploys is not finished. Finished means: the pods can be restarted, rolled and drained
while the service keeps answering, and nothing in the image or the chart runs as root or holds a password. Every
rule below exists because a chart that skipped it dropped requests or failed a review.

## 1. Read the service before writing anything

For each service, write down from the code (not the README alone): the port it listens on, every environment
variable it reads, its health and readiness endpoints and what each one checks, its dependencies (database, other
services), and any step that must run before it is ready (database migrations). Say which of these you found where.

## 2. Images

- Multi-stage build: build tools in the first stage, only the runtime and the app in the last.
- A small runtime base: `python:<version>-slim` for Python, `gcr.io/distroless/static-debian12:nonroot` or
  `scratch` for a static Go binary. Pin the base tag; never `latest`.
- **The last stage runs as a numeric, non-root user**: `USER 10001` (or `USER 65532:65532` on distroless).
  Kubernetes can only prove `runAsNonRoot` against a number; `USER nonroot` makes the pod fail to start.
- Keep tests, caches, `.git` and virtual environments out with a `.dockerignore`.
- `CMD`/`ENTRYPOINT` in JSON form, so the process gets SIGTERM directly.
- Lint with `hadolint`; fix findings rather than ignoring them, and say why if one must be ignored.
- Images are named `northstar/<service>:<version>`, where the version is the chart's `appVersion`.

## 3. Layout

- One chart per service in `deploy/charts/<service>/`, with `values.yaml` (safe defaults), `values-dev.yaml`
  and `values-prod.yaml`. Plain manifests, when asked for, go in `deploy/manifests/<service>/`.
- Things only the local cluster needs (a dev PostgreSQL, its Secret) go in `deploy/dev/`, never in a service chart.
  Production uses a managed database.

## 4. The house checklist for every workload

It applies to Deployments, StatefulSets and Argo Rollouts alike. Items 1 and 5 are asked only of pods a Service
selects; every other item is asked of every pod.

**A process that serves no traffic** (a queue worker, a consumer, a scheduler) has no Service, so it gets no
readiness probe and no preStop pause from this checklist, and no HTTP port is invented for it. Give it a liveness
check only if the process already offers one (an existing health port, or an `exec` probe of something it already
does); otherwise omit the probe. Its drain is handled by `terminationGracePeriodSeconds` and the app's own SIGTERM
handling. **The application is never changed to satisfy the checklist**: no HTTP server, endpoint or port added to
code so a probe has something to call. If a rule cannot be met without touching the code, say so and stop. A
Service must not select pods that declare no port.

1. **Readiness probe** (pods a Service selects) on the endpoint that says "I can serve" (`/readyz` when the service has one), and a separate
   **liveness probe** on the endpoint that says "the process is alive" (`/healthz`). Liveness never checks a
   dependency: a database outage must not restart every pod.
2. **At least 2 replicas in prod** (`values-prod.yaml`); 1 is fine in dev.
3. **Rolling update with `maxUnavailable: 0` and `maxSurge: 1`**: a new pod is ready before an old one goes.
4. **A PodDisruptionBudget** with `maxUnavailable: 1`, selecting the Deployment's pod labels. Never `minAvailable`
   equal to the replica count: that blocks every drain.
5. **A preStop pause** (pods a Service selects) so the pod leaves the Service's endpoints before it stops:
   `lifecycle.preStop.sleep.seconds: 5` (the built-in sleep action; distroless images have no `sleep` binary for
   an `exec` hook), and `terminationGracePeriodSeconds` longer than the pause plus the app's own shutdown.
6. **Resources**: `requests.cpu`, `requests.memory` and `limits.memory` (equal to the memory request). No CPU limit.
7. **Security context**: `runAsNonRoot: true`, `runAsUser` the image's numeric user, `allowPrivilegeEscalation:
   false`, `capabilities.drop: [ALL]`, `seccompProfile.type: RuntimeDefault`.
8. **Image tag** from `.Values.image.tag`, defaulting to `.Chart.AppVersion`; never `latest`.
9. **No credential in a manifest or a values file.** Database URLs and API keys come from a Secret
   (`valueFrom.secretKeyRef`); the chart takes the Secret's name as a value.
10. **Migrations** run as a Job named per release revision (`<release>-migrate-<revision>`), with
    `ttlSecondsAfterFinished` and the same security context. The app's readiness probe holds traffic until the
    schema is ready, so no ordering hooks are needed.

## 5. Verify before you call it done

Run, from the repository root, for each chart:

```bash
scripts/verify.sh deploy/charts/<service>      # the copy in this skill's folder
```

It runs `helm lint` with both values files, renders the prod values, and checks the render with `kubeconform` and
the house policy (`policy/house.rego`, conftest). If `helm`, `kubeconform` or `conftest` is missing the script fails:
a check that did not run is not a pass. Install the tool and run it again. Quote the result. A clean render proves the YAML is valid and
follows the checklist; it does not prove the service stays up. Say what you did not check: the images built and
their size, and the restart and drain test on a cluster (`python3 -m checkers.m6.check live` in Northstar's labs).

## 6. Change plan

For more than one file, show the plan first: the files you will write, and for each rule above where it lives.
Never weaken a rule to get a check green (drop the PDB, lower prod replicas, remove a probe); stop and say which
rule is in the way and why.
