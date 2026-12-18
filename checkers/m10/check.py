"""M10 checker: releases go out through Git and Argo CD; the migration runs before the services; a canary promotes a
good build, rolls back a bad one, and does not promote a canary that served no traffic.

  python3 -m checkers.m10.check draft --file waves.txt
      Your turn first: one line per item, "<wave> <name>", for northstar-secrets, postgres, orders-api-migrate,
      orders-api and inventory-api. Passes when the database comes before the migration and the migration before
      both services, each in a wave of its own.
  python3 -m checkers.m10.check repo --repo PATH
      Offline, on main as the GitOps remote has it (PATH's remote "gitops", as labs/m10/gitops.sh made it): renders
      deploy/dev and both charts with their dev values the way Argo CD does (helm template) and judges
      - waves: the database's wave < the migration's < every service resource's; the migration is an Argo CD Sync
        hook with hook-delete-policy BeforeHookCreation (a plain Job keeps one name under Argo CD, and its next
        change fails with "field is immutable");
      - the canary: inventory-api is an Argo Rollouts Rollout whose steps run an analysis before full weight, and the
        AnalysisTemplate it names exists;
      - the analysis: every query selects the canary's pods (rollouts_pod_template_hash); a traffic check needs a
        result above a minimum greater than 0; an error check; and no condition or query lets "no data" pass
        (isNaN, len(result) == 0 ||, or vector(0) in the error query; on the traffic query it is safe: no data
        becomes 0 requests, which fails the minimum);
      - the notes: every commit on main after the tag m10-start that changed deploy/ (merges aside) has a
        "Blast radius:" line and a "Roll back:" line.
  python3 -m checkers.m10.check live [--context kind-m10-gitops]
      On the cluster: Argo CD's northstar is Synced to main on the remote and Healthy; the latest migration Job is an
      Argo CD hook that completed, and every ReplicaSet created since it started was created after it finished;
      inventory-api's Rollout is fully promoted.
  python3 -m checkers.m10.check canary [--context kind-m10-gitops] [--repo PATH]
      The outcome, caused by the checker: in a scratch namespace (m10-check) it runs a copy of the inventory-api
      Rollout and analysis rendered from main, with its own load generator, and releases three times: the good
      build 0.2.0 with traffic (must reach 100%), the bad build 0.3.0 with traffic (must be aborted, every ready pod
      back on 0.2.0), and 0.3.0 with no traffic (must not be promoted). About 7 minutes; the namespace is deleted
      at the end.
  python3 -m checkers.m10.check yourcall [--context ...] --repo PATH
      "Your call": the same scratch copy, two releases with traffic: the good build 0.2.0 must still reach 100%,
      and 0.4.0, a build that fails 10% of reads, must be aborted. About 5 minutes.
  python3 -m checkers.m10.check all --repo PATH [--context ...]
      repo, live and canary.

M10_CLUSTER names the cluster as in gitops.sh (default m10-gitops). Needs helm and kubectl; PyYAML for repo and
canary. It judges outcomes, never compares your files with an answer. Exit code 0 means pass.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRATCH_NS = "m10-check"
WAVE = "argocd.argoproj.io/sync-wave"
HOOK = "argocd.argoproj.io/hook"
HOOK_DELETE = "argocd.argoproj.io/hook-delete-policy"
PHASES = {"PreSync": -1, "Sync": 0, "PostSync": 1}
DRAFT_ITEMS = ("northstar-secrets", "postgres", "orders-api-migrate", "orders-api", "inventory-api")
CANARY_HASH = "rollouts_pod_template_hash"
NO_DATA_PASSES = [
    (re.compile(r"isNaN\s*\("), "isNaN(...) in a condition"),
    (re.compile(r"len\(result\)\s*==\s*0\s*\|\|"), "len(result) == 0 || in a condition"),
]
OR_VECTOR = re.compile(r"or\s+vector\(\s*0\s*\)")


def context(env=None):
    env = os.environ if env is None else env
    return "kind-" + (env.get("M10_CLUSTER") or "m10-gitops")


def report(ok, notes, title):
    print(f"{'PASS' if ok else 'NOT yet'}  {title}")
    for n in notes:
        print(f"        - {n}")
    return ok


# --- Your turn first ------------------------------------------------------------------------------------------

def parse_draft(text):
    waves = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        try:
            waves[parts[1]] = int(parts[0])
        except (IndexError, ValueError):
            continue
    return waves


def judge_draft(waves):
    notes = [f"no line for {n}" for n in DRAFT_ITEMS if n not in waves]
    if notes:
        return False, notes
    db = max(waves["northstar-secrets"], waves["postgres"])
    mig = waves["orders-api-migrate"]
    if not db < mig:
        notes.append("the migration needs the database: put it in a later wave than postgres and its Secret")
    for s in ("orders-api", "inventory-api"):
        if not mig < waves[s]:
            notes.append(f"{s} must start after the migration: give it a later wave than orders-api-migrate")
    if not notes:
        notes.append(f"database {db}, migration {mig}, services {waves['orders-api']} and {waves['inventory-api']}")
    return not any("must" in n or "needs" in n for n in notes), notes


# --- waves ----------------------------------------------------------------------------------------------------

def annotations(doc):
    return (doc.get("metadata") or {}).get("annotations") or {}


def order_key(doc):
    """(phase, wave) in the order Argo CD applies it. A resource that is not a hook is in the Sync phase."""
    a = annotations(doc)
    phase = PHASES.get(a.get(HOOK, "Sync").split(",")[0].strip(), 0)
    try:
        w = int(a.get(WAVE, "0"))
    except ValueError:
        w = 0
    return (phase, w)


def name(doc):
    return (doc.get("metadata") or {}).get("name", "?")


def judge_waves(database, migrations, services):
    notes, ok = [], True
    if not database or not migrations or not services:
        return False, ["could not find the database, the migration Job and the services in the rendered manifests"]
    db_last = max(order_key(d) for d in database)
    for m in migrations:
        a = annotations(m)
        if HOOK not in a:
            ok = False
            notes.append(f"{name(m)} is a plain Job: Argo CD renders charts with helm template, where the release revision "
                         "is always 1, so it keeps one name and its next change fails to sync with 'field is immutable'. "
                         "Make it an Argo CD Sync hook")
        elif "BeforeHookCreation" not in a.get(HOOK_DELETE, ""):
            ok = False
            notes.append(f"{name(m)} is a hook without hook-delete-policy BeforeHookCreation: the next sync cannot "
                         "create it again while the last run's Job is there")
        if not db_last < order_key(m):
            ok = False
            notes.append(f"{name(m)} runs before or with the database (order {order_key(m)} vs {db_last}): "
                         "it cannot connect and fails until the database is up")
    mig_last = max(order_key(m) for m in migrations)
    for s in services:
        if not mig_last < order_key(s):
            ok = False
            notes.append(f"{s.get('kind')} {name(s)} is applied with or before the migration (order {order_key(s)}); "
                         "it must come after it")
    if ok:
        notes.append(f"database {db_last[1]}, migration {mig_last[1]} (an Argo CD {annotations(migrations[0]).get(HOOK)} "
                     f"hook), services {min(order_key(s) for s in services)[1]}")
    return ok, notes


# --- the canary -----------------------------------------------------------------------------------------------

def judge_rollout(rollout, templates):
    if not rollout:
        return False, ["inventory-api is not an Argo Rollouts Rollout: a Deployment has no canary or analysis"]
    steps = (((rollout.get("spec") or {}).get("strategy") or {}).get("canary") or {}).get("steps") or []
    weight, analysed_below_full, names = 0, False, []
    for s in steps:
        if "setWeight" in s:
            weight = s["setWeight"]
        if "analysis" in s:
            names += [t.get("templateName") for t in s["analysis"].get("templates", [])]
            if 0 < weight < 100:
                analysed_below_full = True
    notes = []
    if not analysed_below_full:
        notes.append("no analysis step while only part of the traffic is on the new version")
    have = {name(t) for t in templates}
    for n in names:
        if n not in have:
            notes.append(f"the Rollout names the AnalysisTemplate {n}, which is not in the chart")
    ok = not notes
    if ok:
        notes.append(f"{rollout['spec'].get('replicas')} replicas; steps: " + ", ".join(
            next(iter(s)) + (f" {s['setWeight']}" if "setWeight" in s else "") for s in steps))
    return ok, notes


def _metrics(template):
    return ((template or {}).get("spec") or {}).get("metrics") or []


def _query(m):
    return ((m.get("provider") or {}).get("prometheus") or {}).get("query", "")


def _minimum(cond):
    m = re.search(r"result\[0\]\s*>=?\s*([0-9.]+)", cond or "")
    return float(m.group(1)) if m else None


def judge_analysis(template):
    metrics = _metrics(template)
    notes, ok = [], True
    traffic = error = None
    for m in metrics:
        q, cond = _query(m), m.get("successCondition", "") + " " + m.get("failureCondition", "")
        if CANARY_HASH not in q:
            ok = False
            notes.append(f"{m.get('name')}: the query does not select the canary's pods ({CANARY_HASH}), so it judges "
                         "the stable version too")
        for rx, what in NO_DATA_PASSES:
            if rx.search(cond):
                ok = False
                notes.append(f"{m.get('name')}: {what} lets no data pass: a canary that served nothing would be promoted")
        if OR_VECTOR.search(q) and re.search(r'status=~?"5', q):
            ok = False
            notes.append(f"{m.get('name')}: 'or vector(0)' turns no data into 0 errors: a canary that served nothing "
                         "would be promoted")
        if re.search(r'status=~?"5', q):
            error = m
        elif "rate(" in q or "increase(" in q:
            traffic = m
    if error is None:
        ok = False
        notes.append("no error check (a query on the canary's 5xx answers)")
    if traffic is None:
        ok = False
        notes.append("no traffic check: an error check alone has nothing to count when the canary gets no traffic")
    else:
        low = _minimum(traffic.get("successCondition"))
        if not low:
            ok = False
            notes.append(f"{traffic.get('name')}: the traffic check needs a minimum above 0 (result[0] >= N)")
        elif ok:
            notes.append(f"{traffic.get('name')}: at least {low:g} request(s) a second on the canary; "
                         f"{error.get('name')}: {error.get('successCondition')}")
    return ok, notes


# --- change-risk notes ----------------------------------------------------------------------------------------

def judge_notes(commits):
    """commits: (sha, subject, body) of the non-merge commits on main after m10-start that changed deploy/."""
    if not commits:
        return False, ["no change to deploy/ on main after m10-start yet"]
    notes, ok = [], True
    for sha, subject, body in commits:
        missing = [k for k in ("Blast radius:", "Roll back:") if k.lower() not in body.lower()]
        if missing:
            ok = False
            notes.append(f"{sha[:7]} {subject}: no {' and no '.join(missing)} line")
    if ok:
        notes.append(f"{len(commits)} change(s) to deploy/, each with a blast radius and a roll back")
    return ok, notes


# --- live -----------------------------------------------------------------------------------------------------

def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def judge_live_order(job, replicasets):
    """job: the migration Job as the cluster has it (the latest run: BeforeHookCreation deletes the one before).
    replicasets: every ReplicaSet in the namespace. Any ReplicaSet created after the migration started belongs to
    that sync or a later one, and must have been created after the migration finished."""
    if not job:
        return False, ["no migration Job orders-api-migrate in the namespace"]
    if HOOK not in annotations(job):
        return False, ["orders-api-migrate is not an Argo CD hook: it does not run again on the next sync"]
    st = job.get("status") or {}
    if not st.get("completionTime"):
        return False, ["the latest migration has not completed"]
    started = ts(st.get("startTime") or job["metadata"]["creationTimestamp"])
    done = ts(st["completionTime"])
    made = [rs for rs in replicasets if ts(rs["metadata"]["creationTimestamp"]) >= started]
    if not made:
        return True, [f"the latest migration ran {started:%H:%M:%S} to {done:%H:%M:%S}; no ReplicaSet was created "
                      "since, so this sync started no new pods to order"]
    early = [name(rs) for rs in made if ts(rs["metadata"]["creationTimestamp"]) < done]
    if early:
        return False, [f"created while the migration was still running: {', '.join(early)}"]
    return True, [f"migration {started:%H:%M:%S} to {done:%H:%M:%S}; created after it: " + ", ".join(
        f"{name(rs)} {ts(rs['metadata']['creationTimestamp']):%H:%M:%S}" for rs in made)]


def judge_promoted(rollout):
    st, want = rollout.get("status") or {}, (rollout.get("spec") or {}).get("replicas", 1)
    ok = (st.get("phase") == "Healthy" and st.get("stableRS") == st.get("currentPodHash")
          and st.get("availableReplicas", 0) >= want and not st.get("abort"))
    return ok, [f"phase {st.get('phase')}, stable {st.get('stableRS')}, newest {st.get('currentPodHash')}, "
                f"{st.get('availableReplicas', 0)}/{want} available"]


def judge_canary(good, bad, quiet):
    notes, ok = [], True
    if good.get("outcome") != "promoted":
        ok = False
        notes.append(f"the good release (0.2.0, with traffic) did not reach 100%: {good.get('outcome')}")
    else:
        notes.append(f"good release 0.2.0 with traffic: promoted to 100% in {good.get('seconds', '?')} s")
    for label, r, why in (("bad build 0.3.0 with traffic", bad, "the bad build"),
                          ("bad build 0.3.0 with no traffic", quiet, "a canary with no traffic")):
        if r.get("outcome") == "promoted":
            ok = False
            notes.append(f"{label}: PROMOTED. {why[0].upper() + why[1:]} must not reach 100%")
        elif r.get("outcome") != "aborted":
            ok = False
            notes.append(f"{label}: {r.get('outcome')} (expected an automatic abort)")
        elif any(i != "0.2.0" for i in r.get("ready_images", [])) or not r.get("ready_images"):
            ok = False
            notes.append(f"{label}: aborted, but the ready pods run {r.get('ready_images')}")
        else:
            notes.append(f"{label}: aborted after {r.get('seconds', '?')} s ({r.get('reason', '')}); "
                         f"{len(r['ready_images'])} ready pods on 0.2.0")
    return ok, notes


def judge_yourcall(good, ten):
    notes, ok = [], True
    if good.get("outcome") != "promoted":
        ok = False
        notes.append(f"the good release (0.2.0) did not reach 100% ({good.get('outcome')}): a line that stops a good "
                     "build is too strict, or the traffic check failed")
    else:
        notes.append(f"good release 0.2.0: promoted in {good.get('seconds', '?')} s")
    if ten.get("outcome") == "promoted":
        ok = False
        notes.append("the build that fails 10% of reads (0.4.0) was PROMOTED: your line lets it through")
    elif ten.get("outcome") != "aborted" or any(i != "0.2.0" for i in ten.get("ready_images", [])) or not ten.get("ready_images"):
        ok = False
        notes.append(f"0.4.0 (10% of reads fail): {ten.get('outcome')}, ready pods {ten.get('ready_images')}")
    else:
        notes.append(f"0.4.0 (10% of reads fail): aborted after {ten.get('seconds', '?')} s; ready pods back on 0.2.0")
    return ok, notes


# --- reading the repository and the cluster -------------------------------------------------------------------

def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def kubectl(ctx, *args, check=True):
    r = run(["kubectl", "--context", ctx, *args])
    if check and r.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)}: {r.stderr.strip()}")
    return r


def kjson(ctx, *args):
    r = kubectl(ctx, *args, "-o", "json", check=False)
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None


def export_main(repo, dest):
    """main as the GitOps remote has it, into dest."""
    ref = "gitops/main"
    run(["git", "-C", str(repo), "fetch", "-q", "gitops"])
    if run(["git", "-C", str(repo), "rev-parse", "-q", "--verify", ref]).returncode != 0:
        ref = "main"
    p = subprocess.run(["git", "-C", str(repo), "archive", ref, "deploy"], capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(f"git archive {ref}: {p.stderr.decode().strip()}")
    subprocess.run(["tar", "-x", "-C", str(dest)], input=p.stdout, check=True)
    return ref


def render(dest):
    import yaml
    docs = {"database": [], "orders-api": [], "inventory-api": []}
    for f in sorted((dest / "deploy" / "dev").glob("*.yaml")):
        docs["database"] += [d for d in yaml.safe_load_all(f.read_text()) if d]
    for chart in ("orders-api", "inventory-api"):
        path = dest / "deploy" / "charts" / chart
        r = run(["helm", "template", chart, str(path), "-f", str(path / "values-dev.yaml")])
        if r.returncode != 0:
            raise RuntimeError(f"helm template {chart}: {r.stderr.strip()}")
        docs[chart] = [d for d in yaml.safe_load_all(r.stdout) if d]
    return docs


WORKLOADS = ("Deployment", "Rollout", "StatefulSet", "DaemonSet")


def split(docs):
    database = [d for d in docs["database"] if d.get("kind") in ("Secret", "StatefulSet", "Service")]
    every = docs["orders-api"] + docs["inventory-api"]
    migrations = [d for d in every if d.get("kind") == "Job"]
    services = [d for d in every if d.get("kind") not in ("Job", "AnalysisTemplate")]
    return database, migrations, services


def deploy_commits(repo, ref):
    if run(["git", "-C", str(repo), "rev-parse", "-q", "--verify", "m10-start"]).returncode != 0:
        return None
    r = run(["git", "-C", str(repo), "log", "--no-merges", "--format=%H%x1f%s%x1f%B%x1e", f"m10-start..{ref}", "--", "deploy"])
    out = []
    for rec in r.stdout.split("\x1e"):
        parts = rec.strip("\n").split("\x1f")
        if len(parts) == 3:
            out.append(tuple(parts))
    return out


def mode_repo(repo):
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        dest = Path(t)
        ref = export_main(repo, dest)
        docs = render(dest)
    database, migrations, services = split(docs)
    a = report(*judge_waves(database, migrations, services), f"waves on {ref}: the database, then the migration, then the services")
    rollout = next((d for d in docs["inventory-api"] if d.get("kind") == "Rollout"), None)
    templates = [d for d in docs["inventory-api"] if d.get("kind") == "AnalysisTemplate"]
    b = report(*judge_rollout(rollout, templates), "inventory-api is a canary with an analysis before full weight")
    named = [t.get("templateName") for s in ((((rollout or {}).get("spec") or {}).get("strategy") or {}).get("canary") or {}).get("steps", [])
             if "analysis" in s for t in s["analysis"].get("templates", [])]
    tmpl = next((t for t in templates if name(t) in named), templates[0] if templates else None)
    c_ = report(*judge_analysis(tmpl), "the analysis judges the canary, needs traffic, and never passes on no data")
    commits = deploy_commits(repo, ref)
    if commits is None:
        d = report(False, ["no tag m10-start in the repository (Before you start makes it)"], "change-risk notes")
    else:
        d = report(*judge_notes(commits), "every change to deploy/ carries a change-risk note")
    return a and b and c_ and d


def mode_live(ctx, repo=None):
    app = kjson(ctx, "-n", "argocd", "get", "application", "northstar")
    if not app:
        return report(False, [f"no Application northstar on {ctx}"], "Argo CD applies main")
    st = app["status"]
    rev = (st.get("sync") or {}).get("revisions") or [(st.get("sync") or {}).get("revision")]
    notes = [f"sync {st['sync']['status']} at {str(rev[0])[:7]}, health {st['health']['status']}"]
    ok = st["sync"]["status"] == "Synced" and st["health"]["status"] == "Healthy"
    if repo:
        run(["git", "-C", str(repo), "fetch", "-q", "gitops"])
        main = run(["git", "-C", str(repo), "rev-parse", "gitops/main"]).stdout.strip()
        if main and str(rev[0]) != main:
            ok = False
            notes.append(f"main on the remote is {main[:7]}: Argo CD has not synced it yet (wait, or check its status)")
    a = report(ok, notes, "Argo CD applies main")
    job = kjson(ctx, "-n", "northstar", "get", "job", "orders-api-migrate")
    rs = (kjson(ctx, "-n", "northstar", "get", "replicasets") or {}).get("items", [])
    b = report(*judge_live_order(job, rs), "the migration ran before the services it started")
    ro = kjson(ctx, "-n", "northstar", "get", "rollout", "inventory-api")
    c_ = report(*(judge_promoted(ro) if ro else (False, ["no Rollout inventory-api"])), "inventory-api's last release is fully promoted")
    return a and b and c_


# --- the canary experiments ------------------------------------------------------------------------------------

LOAD = """apiVersion: apps/v1
kind: Deployment
metadata: {name: check-load}
spec:
  replicas: 1
  selector: {matchLabels: {app: check-load}}
  template:
    metadata: {labels: {app: check-load}}
    spec:
      containers:
        - name: load
          image: curlimages/curl:8.11.1
          command: [/bin/sh, -c]
          args: ["while true; do for id in PROD-001 PROD-002 PROD-003 PROD-004; do curl -s -m 2 -o /dev/null http://inventory-api:8081/api/v1/products/$id; done; sleep 0.3; done"]
          resources: {requests: {cpu: 10m, memory: 16Mi}, limits: {memory: 32Mi}}
"""


def scratch_docs(docs):
    """The inventory-api Rollout, its Service and analysis, for the scratch namespace: no Argo CD annotations, and a
    pod label that makes the canary's hash differ from the real Rollout's (the analysis selects by that hash)."""
    out = []
    for d in docs["inventory-api"]:
        if d.get("kind") not in ("Rollout", "Service", "AnalysisTemplate"):
            continue
        d = json.loads(json.dumps(d))
        d["metadata"].pop("annotations", None)
        d["metadata"]["namespace"] = SCRATCH_NS
        if d["kind"] == "Rollout":
            d["spec"]["template"]["metadata"].setdefault("labels", {})["m10-check"] = "scratch"
            d["spec"]["template"]["spec"]["containers"][0]["image"] = "northstar/inventory-api:0.1.0"  # the first version
        out.append(d)
    return out


def set_image(ctx, tag):
    # a JSON patch of the one field: a merge patch would replace the whole containers list (ports, probes and all)
    patch = json.dumps([{"op": "replace", "path": "/spec/template/spec/containers/0/image",
                         "value": f"northstar/inventory-api:{tag}"}])
    kubectl(ctx, "-n", SCRATCH_NS, "patch", "rollout", "inventory-api", "--type", "json", "-p", patch)


def ready_images(ctx):
    pods = (kjson(ctx, "-n", SCRATCH_NS, "get", "pods", "-l", "app=inventory-api") or {}).get("items", [])
    out = []
    for p in pods:
        cs = (p.get("status") or {}).get("containerStatuses") or []
        if p["metadata"].get("deletionTimestamp") or not cs or not cs[0].get("ready"):
            continue
        out.append(p["spec"]["containers"][0]["image"].rsplit(":", 1)[-1])
    return sorted(out)


def wait_outcome(ctx, timeout=300, verbose=True):
    t0 = time.time()
    seen_new = False
    while time.time() - t0 < timeout:
        time.sleep(5)
        r = kjson(ctx, "-n", SCRATCH_NS, "get", "rollout", "inventory-api") or {}
        st = r.get("status") or {}
        if st.get("abort"):
            time.sleep(10)  # let the canary pod go
            return {"outcome": "aborted", "seconds": int(time.time() - t0), "reason": (st.get("message") or "")[:160],
                    "ready_images": ready_images(ctx)}
        if st.get("currentPodHash") and st.get("currentPodHash") != st.get("stableRS"):
            seen_new = True
        if seen_new and st.get("phase") == "Healthy" and st.get("stableRS") == st.get("currentPodHash"):
            return {"outcome": "promoted", "seconds": int(time.time() - t0), "ready_images": ready_images(ctx)}
    return {"outcome": "timeout", "seconds": timeout}


def last_measurements(ctx):
    runs = (kjson(ctx, "-n", SCRATCH_NS, "get", "analysisruns") or {}).get("items", [])
    if not runs:
        return ""
    runs.sort(key=lambda x: x["metadata"]["creationTimestamp"])
    out = []
    for m in (runs[-1].get("status") or {}).get("metricResults", []):
        vals = [x.get("value") for x in m.get("measurements", [])]
        out.append(f"{m['name']} {m.get('phase')} {', '.join(str(v) for v in vals)}")
    return "; ".join(out)


def scratch_setup(ctx, repo):
    import tempfile
    import yaml
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)
        export_main(repo, dest)
        docs = render(dest)
    objs = scratch_docs(docs)
    tmpl = next((d for d in objs if d["kind"] == "AnalysisTemplate"), None)
    if not any(d["kind"] == "Rollout" for d in objs):
        raise RuntimeError("no inventory-api Rollout on main to test")
    kubectl(ctx, "delete", "namespace", SCRATCH_NS, "--ignore-not-found", "--wait=true")
    kubectl(ctx, "create", "namespace", SCRATCH_NS)
    r = run(["kubectl", "--context", ctx, "-n", SCRATCH_NS, "apply", "-f", "-"],
            input="\n---\n".join(yaml.safe_dump(d) for d in objs) + "\n---\n" + LOAD)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    print(f"  scratch namespace {SCRATCH_NS}: inventory-api 0.1.0, 4 pods, its own load; waiting for it to be ready ...")
    kubectl(ctx, "-n", SCRATCH_NS, "wait", "--for=condition=Available", "rollout/inventory-api", "--timeout=180s", check=False)
    kubectl(ctx, "-n", SCRATCH_NS, "rollout", "status", "deployment/check-load", "--timeout=120s")
    time.sleep(30)  # some traffic history for the stable pods
    for m in _metrics(tmpl):
        print(f"      {m.get('name')}: {m.get('successCondition')}")


def release(ctx, tag, label):
    print(f"  {label} ...")
    set_image(ctx, tag)
    out = wait_outcome(ctx)
    out["measured"] = last_measurements(ctx)
    print(f"      {out['outcome']} after {out.get('seconds')} s; {out['measured']}")
    return out


def back_to_stable(ctx):
    set_image(ctx, "0.2.0")  # what a revert on main does
    time.sleep(15)


def mode_canary(ctx, repo):
    try:
        scratch_setup(ctx, repo)
        good = release(ctx, "0.2.0", "1/3 release 0.2.0 (good) with traffic")
        bad = release(ctx, "0.3.0", "2/3 release 0.3.0 (bad build: 40% of reads fail) with traffic")
        back_to_stable(ctx)
        kubectl(ctx, "-n", SCRATCH_NS, "scale", "deployment/check-load", "--replicas=0")
        print("  load stopped; waiting 70 s for the last minute of traffic to leave rate() ...")
        time.sleep(70)
        quiet = release(ctx, "0.3.0", "3/3 release 0.3.0 again with no traffic")
    finally:
        kubectl(ctx, "delete", "namespace", SCRATCH_NS, "--wait=false", check=False)
    return report(*judge_canary(good, bad, quiet), "a good build reaches 100%, a bad one rolls back, a quiet canary is not promoted")


def mode_yourcall(ctx, repo):
    try:
        scratch_setup(ctx, repo)
        good = release(ctx, "0.2.0", "1/2 release 0.2.0 (good) with traffic")
        ten = release(ctx, "0.4.0", "2/2 release 0.4.0 (10% of reads fail) with traffic")
    finally:
        kubectl(ctx, "delete", "namespace", SCRATCH_NS, "--wait=false", check=False)
    return report(*judge_yourcall(good, ten), "a build that fails 10% of reads is rolled back; a good one still goes out")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Module 10 outcome checker")
    ap.add_argument("mode", choices=["draft", "repo", "live", "canary", "yourcall", "all"])
    ap.add_argument("--file")
    ap.add_argument("--repo", type=Path)
    ap.add_argument("--context")
    a = ap.parse_args(argv)
    ctx = a.context or context()
    if a.mode == "draft":
        if not a.file:
            ap.error("draft needs --file")
        ok = report(*judge_draft(parse_draft(Path(a.file).read_text())), "your wave order")
    else:
        if a.mode in ("repo", "canary", "yourcall", "all") and not a.repo:
            ap.error(f"{a.mode} needs --repo")
        for tool in ("helm", "kubectl", "git"):
            if not shutil.which(tool):
                print(f"{tool} not found on PATH", file=sys.stderr)
                return 2
        try:
            if a.mode == "repo":
                ok = mode_repo(a.repo)
            elif a.mode == "live":
                ok = mode_live(ctx, a.repo)
            elif a.mode == "canary":
                ok = mode_canary(ctx, a.repo)
            elif a.mode == "yourcall":
                ok = mode_yourcall(ctx, a.repo)
            else:
                ok = mode_repo(a.repo)
                ok = mode_live(ctx, a.repo) and ok
                ok = mode_canary(ctx, a.repo) and ok
        except (RuntimeError, ImportError) as e:
            ok = report(False, [str(e).strip()[:400]], a.mode)
    print(f"m10 {a.mode}: {'PASS' if ok else 'NOT yet'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
