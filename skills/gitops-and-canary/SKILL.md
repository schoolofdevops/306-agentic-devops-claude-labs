---
name: gitops-and-canary
description: Northstar's way to ship through Git and Argo CD - sync waves that run the database migration before the services, an Argo Rollouts canary judged on the service's objective, and a change-risk note on every change. Use when asked to "release", "deploy a new version", "add a canary", "progressive delivery", "sync waves", "order the migration", "roll back a release", or to change anything under deploy/ that Argo CD applies. Not for reading a live incident (on-call-triage) and not for writing objectives (observability-setup).
---

# Ship through Git: waves, a canary, and a note a reviewer can act on

Argo CD applies whatever is on `main` of the deployment repository. So the change you write is the deployment:
nobody runs `kubectl apply` or `helm upgrade`, and you never do either. Your job is a change on a branch that a
person can review in a minute and that Argo CD can apply safely without anyone watching.

## 0. The path, every time

1. Read first: `deploy/` (the charts, `deploy/dev/`), `observability/slo.toml`, and how the Argo CD Application
   reads them (the person can tell you; in the course it is `labs/m10/cluster/northstar-app.yaml`). Say what runs
   now before you change anything.
2. Work on a new branch made from your local `main`: `git switch -c <branch> main`. Never start it from a
   remote-tracking branch (`gitops/main`): Git then writes a tracking setting to `.git/config`, the sandbox refuses
   that write, and the switch fails while the branch is created, so the next commit lands on whatever was checked out.
   After committing, show `git branch --show-current` and `git log --oneline -1` in your report. Do not push, do
   not merge: a person reviews and merges, and Argo CD applies.
3. Never touch the cluster: no `kubectl apply/patch/scale/delete`, no `helm install/upgrade`, no
   `kubectl argo rollouts promote/abort/undo`. Reading the cluster (`kubectl get`) is fine when you have access.
4. Verify locally before you commit: `helm lint` and `helm template` for every chart you changed, and regenerate
   the analysis (section 3) to show it is unchanged or changed on purpose.

## 1. The change-risk note (the commit message body, on every change)

The commit message is what the reviewer reads in `gitops.sh review` and what stays on `main` after the merge.
After the subject line, write these three labelled lines, each specific to this change:

```
Blast radius: <what changes for which service and how many pods, what customers could notice, what does not change>
Roll back: <the exact Git step: `git revert -m 1 <merge>` on main, reviewed and merged like any change; and what
           Argo CD and Argo Rollouts do on their own first, if anything>
Checks: <what you ran (helm lint, helm template, the analysis script) and what the person should watch after merge>
```

A rollback is a change to `main`, never a command against the cluster: selfHeal would undo a hand change, and a
Rollouts abort stops the canary but leaves `main` asking for the bad version (Argo CD shows `Degraded`) until the
revert is merged.

## 2. Sync waves: the database, then the migration, then the services

Argo CD applies one Application's resources wave by wave (lowest first) and waits for each wave to be healthy.

| What | How | Wave |
|---|---|---|
| dev database and its Secret (`deploy/dev/`) | `argocd.argoproj.io/sync-wave: "0"` | 0 |
| the migration Job (`orders-api` chart) | an Argo CD **Sync hook**: `argocd.argoproj.io/hook: Sync`, `argocd.argoproj.io/hook-delete-policy: BeforeHookCreation`, wave `"1"`, a fixed name `<release>-migrate` | 1 |
| everything else in both charts (ConfigMap, Service, PDB, Deployment/Rollout) | `argocd.argoproj.io/sync-wave: "2"` | 2 |

Why a hook and not a plain Job: Argo CD renders charts with `helm template`, where `.Release.Revision` is always 1.
A Job named per revision (the Module 6 rule, which assumed `helm upgrade`) keeps one name under Argo CD, its pod
template is immutable, and the next release fails to sync with `field is immutable` while the Deployment in the
same sync still rolls out. That overrides rule 10 of `containerise-and-chart` for charts Argo CD applies. A hook
runs on every sync, so the migration must be idempotent (Northstar's `src.migrate` is: it applies each file once).

## 3. The canary (Argo Rollouts)

- The service's `Deployment` becomes a `Rollout` (`apiVersion: argoproj.io/v1alpha1`, `kind: Rollout`), same pod
  template, same labels, same probes. No service mesh: `setWeight` sets the share of **pods**, so use **4 replicas**
  (one canary pod is 25% of the pods). The canary's share of **requests** can differ (long-lived connections, client
  behaviour, uneven request rates): say so in the note, and read the canary's own request rate in the analysis.
- Steps: `setWeight: 25`, `pause: {duration: 30s}` (so the canary's one-minute rate fills), `analysis` with the
  template and `args: [{name: canary-hash, valueFrom: {podTemplateHashValue: Latest}}]`, then `setWeight: 100`.
  Keep `maxUnavailable: 0` and `maxSurge: 1` under `strategy.canary`.
- **The analysis is generated, never written by hand.** Run:

  ```bash
  python3 <this skill>/scripts/canary_analysis.py --slo observability/slo.toml --name <objective> \
      --out deploy/charts/<service>/analysis/canary.yaml
  ```

  It writes two checks on the canary's pods only: `canary-traffic` (at least `--min-rps` requests a second, default
  1) and `canary-error-ratio` (under the objective's fast-burn line, 14.4 x the error budget). The traffic minimum
  catches a canary that served nothing; it is not a sample size. Outside the lab, the team chooses the requests, the
  observation window and the coverage needed to see the failure rate it cares about. Include the file in
  the chart verbatim with a template holding `{{ .Files.Get "analysis/canary.yaml" }}` (Helm must not template it:
  `{{args.canary-hash}}` is for Argo Rollouts).
- **No data never passes.** Never add `isNaN(result)`, `len(result) == 0 ||` or `or vector(0)` to make a quiet
  canary pass: a canary that served no traffic has proved nothing, and such a condition promotes a broken build
  when the traffic stalls. If someone asks for a lower traffic minimum, propose the number with its reason; the
  person decides it.

## 4. A release

A release of a service is one line: `image.tag` in `deploy/charts/<service>/values-dev.yaml`. One release per
change. In the note, say what the canary will do: 25% for 30 seconds, two checks four times 15 seconds apart,
then 100% or an automatic abort back to the stable version.

## 5. Report back

What runs now, the branch and commit, the files changed, the note, what you verified (with the commands), and
anything you did not do because it needs a person (merging, choosing a number).
