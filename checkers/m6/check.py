"""M6 checker: small non-root images, a chart per service that passes the house policy, and a service that keeps
answering while its pods are replaced.

  python3 -m checkers.m6.check static --repo PATH
      Offline. In your Northstar repository: each service's Dockerfile ends as a numeric, non-root user and passes
      hadolint; a chart for orders-api and for inventory-api (found by the name in Chart.yaml), each with
      values-dev.yaml and values-prod.yaml; `helm lint` passes with both; the prod render (release name = service
      name) has a Service named after the service on its port (orders-api calls http://inventory-api:8081), and
      passes kubeconform and the house policy (conftest, checkers/m6/policy/house.rego).
  python3 -m checkers.m6.check images [--tag 0.1.0]
      Reads the built images northstar/orders-api:TAG and northstar/inventory-api:TAG from Docker (builds nothing):
      the user is a number other than 0, and `docker image inspect`'s Size is under the limit
      (orders-api 300 MB, inventory-api 50 MB).
  python3 -m checkers.m6.check live [--context kind-m6] [--namespace northstar]
      On the cluster: starts a load pod that calls both services about ten times a second, restarts both
      Deployments (a rolling restart), then evicts every pod of each one the way a node drain does (retrying when a
      disruption budget says wait), and passes only when each Deployment had at least one pod really evicted and
      came back Available, and not one request failed.
  python3 -m checkers.m6.check yourcall --repo PATH
      "Your call": each prod Deployment spreads its pods across nodes (a topologySpreadConstraint on
      kubernetes.io/hostname that selects its own pods), and the static check still passes. It reports whether the
      rule is a guarantee (DoNotSchedule) or a preference (ScheduleAnyway).

With no sub-command it runs static, images and live, and prints `m6: PASS` only when all three pass. It judges
outcomes; it never compares your files with an answer. Tools: helm, kubectl and docker from your machine;
conftest 0.71.1, kubeconform 0.8.0 and hadolint 2.15.1 from checkers/m6/tools.sh. Exit code 0 means pass.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
POLICY = Path(__file__).resolve().parent / "policy"
TOOLS_BIN = ROOT / ".tools" / "bin"
SERVICES = ("orders-api", "inventory-api")
SIZE_LIMIT_MB = {"orders-api": 300, "inventory-api": 50}
SERVICE_PORT = {"orders-api": 8080, "inventory-api": 8081}  # the names and ports the services call each other by
KUBERNETES_VERSION = "1.35.0"  # the node image kind 0.31 starts by default
LOAD_IMAGE = "curlimages/curl:8.11.1"
TARGETS = {  # name in the load log -> URL inside the cluster
    "orders": "http://orders-api:8080/api/v1/orders?limit=1",
    "inventory": "http://inventory-api:8081/api/v1/products",
}
MIN_REQUESTS = 100  # per target; fewer means the test did not run long enough to mean anything
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".tools"}


@dataclass
class Result:
    name: str
    ok: bool
    lines: list = field(default_factory=list)


def run_cmd(cmd, input=None, timeout=300):
    try:
        return subprocess.run(cmd, input=input, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return subprocess.CompletedProcess(cmd, 127, "", f"{cmd[0]}: not found")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"timed out after {timeout}s: {' '.join(cmd)}")


def find_tool(name):
    pinned = TOOLS_BIN / name
    if pinned.exists() and os.access(pinned, os.X_OK):
        return str(pinned)
    return shutil.which(name)


# --- Dockerfiles -------------------------------------------------------------------------------------------------

def is_numeric_non_root(user):
    """Kubernetes can prove a user is not root only when the image names it by number (runAsNonRoot)."""
    if not user:
        return False
    uid = str(user).split(":")[0].strip()
    return uid.isdigit() and int(uid) != 0


def final_stage_user(text):
    """The USER in effect at the end of the last build stage, or None when that stage sets none."""
    user = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if re.match(r"(?i)^FROM\s", line):
            user = None
        elif m := re.match(r"(?i)^USER\s+(\S+)", line):
            user = m.group(1)
    return user


def dockerfile_user_findings(repo):
    out = []
    for svc in SERVICES:
        path = Path(repo) / svc / "Dockerfile"
        if not path.exists():
            out.append(f"{svc}/Dockerfile: no Dockerfile")
            continue
        user = final_stage_user(path.read_text())
        if not user or user.split(":")[0] in ("root", "0"):
            out.append(f"{svc}/Dockerfile: the final stage runs as root (no USER, or USER root)")
        elif not is_numeric_non_root(user):
            out.append(f"{svc}/Dockerfile: USER {user} is not a number; Kubernetes cannot verify runAsNonRoot "
                       "against a name (use the numeric id, for example 65532:65532)")
    return out


# --- charts ------------------------------------------------------------------------------------------------------

def find_charts(repo):
    charts = {}
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        if "Chart.yaml" in filenames:
            m = re.search(r"(?m)^name:\s*['\"]?([\w.-]+)", (Path(dirpath) / "Chart.yaml").read_text())
            if m and m.group(1) in SERVICES and m.group(1) not in charts:
                charts[m.group(1)] = Path(dirpath)
    return charts


def values_files(chart):
    found = {}
    for env in ("dev", "prod"):
        for name in (f"values-{env}.yaml", f"values.{env}.yaml", f"values-{env}.yml"):
            if (Path(chart) / name).exists():
                found[env] = Path(chart) / name
                break
        else:
            found[env] = None
    return found


def parse_conftest(text):
    fails, warns = [], []
    try:
        data = json.loads(text or "[]")
    except json.JSONDecodeError:
        return [f"conftest output was not JSON: {text[:200]}"], []
    for entry in data:
        fails += [f["msg"] for f in entry.get("failures") or []]
        warns += [w["msg"] for w in entry.get("warnings") or []]
    return fails, warns


def _tools(tools):
    return tools if tools is not None else {t: find_tool(t) for t in ("helm", "conftest", "kubeconform", "hadolint")}


def render(run, helm, svc, chart, values):
    cmd = [helm, "template", svc, str(chart)] + (["-f", str(values)] if values else [])
    return run(cmd)


def check_static(repo, run=run_cmd, tools=None, require_all_tools=True):
    repo = Path(repo)
    tools = _tools(tools)
    lines, ok = [], True
    needed = ("helm", "conftest", "kubeconform", "hadolint") if require_all_tools else ("helm", "conftest")
    missing = [t for t in needed if not tools.get(t)]
    if missing:
        return Result("static", False, [f"{t} not found: install the pinned tools with checkers/m6/tools.sh"
                                        + (" (helm from your package manager)" if t == "helm" else "")
                                        for t in missing])

    # Dockerfiles
    findings = dockerfile_user_findings(repo)
    if tools.get("hadolint"):
        for svc in SERVICES:
            path = repo / svc / "Dockerfile"
            if path.exists():
                p = run([tools["hadolint"], "--no-color", str(path)])
                if p.returncode != 0:
                    findings += [f"hadolint {svc}/Dockerfile: {l.strip()}" for l in (p.stdout + p.stderr).splitlines() if l.strip()]
    if findings:
        ok = False
        lines += findings
    else:
        lines.append("Dockerfiles: numeric non-root user" + (", hadolint clean" if tools.get("hadolint") else ""))

    charts = find_charts(repo)
    for svc in SERVICES:
        chart = charts.get(svc)
        if not chart:
            ok = False
            lines.append(f"no chart for {svc} (a folder with a Chart.yaml whose name is {svc})")
            continue
        rel = chart.relative_to(repo) if chart.is_relative_to(repo) else chart
        vals = values_files(chart)
        for env, path in vals.items():
            if not path:
                ok = False
                lines.append(f"{svc}: no values-{env}.yaml in {rel}")
        lint_bad = []
        for env, path in vals.items():
            if path:
                p = run([tools["helm"], "lint", str(chart), "-f", str(path)])
                if p.returncode != 0:
                    lint_bad.append(f"{svc}: helm lint with values-{env}.yaml failed: "
                                    + " | ".join(l for l in (p.stdout + p.stderr).splitlines() if "ERROR" in l or "Error" in l)[:400])
        if lint_bad:
            ok = False
            lines += lint_bad
        if not vals["prod"]:
            continue
        p = render(run, tools["helm"], svc, chart, vals["prod"])
        if p.returncode != 0:
            ok = False
            lines.append(f"{svc}: helm template with prod values failed: {p.stderr.strip()[:300]}")
            continue
        names = service_findings(svc, list(load_docs(p.stdout)))
        if names:
            ok = False
            lines += [f"{svc}: {n}" for n in names]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / f"{svc}-prod.yaml"
            out.write_text(p.stdout)
            schema_note = ""
            if tools.get("kubeconform"):
                k = run([tools["kubeconform"], "-strict", "-summary", "-kubernetes-version", KUBERNETES_VERSION, str(out)])
                summary = next((l for l in (k.stdout + k.stderr).splitlines() if "Summary" in l), (k.stdout + k.stderr).strip()[:200])
                if k.returncode != 0:
                    ok = False
                    lines.append(f"{svc}: kubeconform: {(k.stdout + k.stderr).strip()[:400]}")
                    continue
                schema_note = f"kubeconform ok ({summary.replace('Summary: ', '')})"
            c = run([tools["conftest"], "test", "--combine", "--no-color", "-o", "json", "--policy", str(POLICY), str(out)])
            fails, warns = parse_conftest(c.stdout)
            if c.returncode != 0 and not fails:
                fails = [f"conftest failed: {(c.stderr or c.stdout).strip()[:300]}"]
        lint_note = "helm lint ok (dev, prod)" if not lint_bad and all(vals.values()) else ""
        if fails:
            ok = False
            lines.append(f"{svc} ({rel}): " + ", ".join(x for x in (lint_note, schema_note) if x)
                         + (", " if lint_note or schema_note else "") + f"the house policy failed {len(fails)} rule(s)")
            lines += [f"  - {f}" for f in fails]
        else:
            lines.append(f"{svc} ({rel}): " + ", ".join(x for x in (lint_note, schema_note, "house policy ok") if x))
        lines += [f"  advice: {w}" for w in warns]
    return Result("static", ok, lines)


# --- images ------------------------------------------------------------------------------------------------------

def check_images(images, limits, run=run_cmd):
    lines, ok = [], True
    for svc, ref in images.items():
        p = run(["docker", "image", "inspect", ref])
        if p.returncode != 0:
            ok = False
            lines.append(f"{svc}: image {ref} not built ({(p.stderr or '').strip()[:120]})")
            continue
        info = json.loads(p.stdout)[0]
        user = (info.get("Config") or {}).get("User") or ""
        size_mb = info.get("Size", 0) / 1_000_000
        limit = limits.get(svc, 300)
        problems = []
        if not user or user.split(":")[0] in ("root", "0"):
            problems.append("runs as root")
        elif not is_numeric_non_root(user):
            problems.append(f"user {user!r} is not a number, so runAsNonRoot cannot verify it")
        if size_mb > limit:
            problems.append(f"{size_mb:.1f} MB is over the {limit} MB limit")
        if problems:
            ok = False
        lines.append(f"{svc} ({ref}): user {user or '(none)'}, {size_mb:.1f} MB (limit {limit})"
                     + ("" if not problems else " -> " + "; ".join(problems)))
    return Result("images", ok, lines)


# --- live ---------------------------------------------------------------------------------------------------------

@dataclass
class Stats:
    total: int = 0
    failed: int = 0
    codes: Counter = field(default_factory=Counter)


def parse_load(text):
    stats = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) != 2 or not parts[1].isdigit():
            continue
        s = stats.setdefault(parts[0], Stats())
        s.total += 1
        s.codes[parts[1]] += 1
        if not parts[1].startswith("2"):
            s.failed += 1
    return stats


def load_script():
    loops = " & ".join(
        f"while true; do echo \"{name} $(curl -s -o /dev/null -m 2 -w '%{{http_code}}' '{url}')\"; sleep 0.1; done"
        for name, url in TARGETS.items())
    return loops + " & wait"


def check_live(namespace, context, run=run_cmd, sleep=time.sleep, evict_timeout=180):
    k = ["kubectl", "--context", context, "-n", namespace]
    lines = []
    for svc in SERVICES:
        p = run(k + ["get", "deployment", svc, "-o", "json"])
        if p.returncode != 0:
            msg = (p.stderr or "").strip()
            if "context" in msg and "does not exist" in msg or "connection refused" in msg or "Unable to connect" in msg:
                return Result("live", False, [f"no cluster ({context}): live check PENDING; create it and deploy both charts first"])
            return Result("live", False, [f"{svc}: no Deployment in namespace {namespace}: {msg[:200]}"])
    run(k + ["delete", "pod", "m6-load", "--ignore-not-found", "--wait=true"])
    p = run(k + ["run", "m6-load", f"--image={LOAD_IMAGE}", "--restart=Never", "--command", "--", "sh", "-c", load_script()])
    if p.returncode != 0:
        return Result("live", False, [f"could not start the load pod: {p.stderr.strip()[:200]}"])
    ok = True
    try:
        w = run(k + ["wait", "--for=condition=Ready", "pod/m6-load", "--timeout=120s"])
        if w.returncode != 0:
            return Result("live", False, [f"the load pod did not start: {w.stderr.strip()[:200]}"])
        sleep(10)  # traffic before anything changes

        names = " ".join(f"deployment/{s}" for s in SERVICES).split()
        r = run(k + ["rollout", "restart"] + names)
        if r.returncode != 0:
            ok = False
            lines.append(f"rolling restart failed: {r.stderr.strip()[:200]}")
            return Result("live", False, lines)
        for svc in SERVICES:
            s = run(k + ["rollout", "status", f"deployment/{svc}", "--timeout=300s"], timeout=320)
            if s.returncode != 0:
                ok = False
                lines.append(f"{svc}: rolling restart did not finish: {(s.stderr or s.stdout).strip()[:200]}")
        lines.append("rolling restart of both Deployments: done")
        sleep(5)

        for svc in SERVICES:
            sel = run(k + ["get", "deployment", svc, "-o", "jsonpath={.spec.selector.matchLabels}"]).stdout
            labels = _selector(sel) or f"app.kubernetes.io/name={svc}"
            listed = run(k + ["get", "pods", "-l", labels, "-o", "json"])
            if listed.returncode != 0:
                ok = False
                lines.append(f"{svc}: could not list its pods ({labels}): {(listed.stderr or '').strip()[:200]}")
                continue
            try:
                items = json.loads(listed.stdout or "{}").get("items", [])
            except json.JSONDecodeError:
                items = []
            # pods the rolling restart is still removing are not part of the drain
            names_ = [i["metadata"]["name"] for i in items if not i["metadata"].get("deletionTimestamp")]
            if not names_:
                ok = False
                lines.append(f"{svc}: no pods to evict with selector {labels}, so the drain tested nothing")
                continue
            waited, evicted, gone = 0, 0, 0
            for pod in names_:
                body = json.dumps({"apiVersion": "policy/v1", "kind": "Eviction",
                                   "metadata": {"name": pod, "namespace": namespace}})
                start = time.monotonic()
                while True:
                    e = run(k + ["create", "--raw", f"/api/v1/namespaces/{namespace}/pods/{pod}/eviction", "-f", "-"], input=body)
                    err = e.stderr or ""
                    if e.returncode == 0:
                        evicted += 1
                        break
                    if "NotFound" in err or "not found" in err:
                        gone += 1
                        break
                    if "disruption budget" in err or "TooManyRequests" in err:
                        waited += 1
                        if time.monotonic() - start > evict_timeout:
                            ok = False
                            lines.append(f"{svc}: eviction of {pod} still refused after {evict_timeout}s")
                            break
                        sleep(3)
                        continue
                    ok = False
                    lines.append(f"{svc}: eviction of {pod} failed: {err.strip()[:200]}")
                    break
            lines.append(f"{svc}: evicted {evicted} pod(s) like a node drain"
                         + (f", {gone} already gone" if gone else "")
                         + (f"; the disruption budget made it wait {waited} time(s)" if waited else
                            "; no disruption budget made it wait"))
            if not evicted:
                ok = False
                lines.append(f"{svc}: no pod was evicted, so the drain tested nothing")
            a = run(k + ["wait", "--for=condition=Available", f"deployment/{svc}", "--timeout=300s"], timeout=320)
            if a.returncode != 0:
                ok = False
                lines.append(f"{svc}: not Available again after the drain: {(a.stderr or a.stdout).strip()[:200]}")
        sleep(10)  # traffic after the last replacement
    finally:
        log = run(k + ["logs", "m6-load"]).stdout
        run(k + ["delete", "pod", "m6-load", "--ignore-not-found", "--wait=false"])
    stats = parse_load(log)
    for name in TARGETS:
        s = stats.get(name, Stats())
        codes = ", ".join(f"{c} x{n}" for c, n in sorted(s.codes.items()) if not c.startswith("2"))
        lines.append(f"{name}: {s.total} requests, {s.failed} failed" + (f" ({codes})" if codes else ""))
        if s.failed:
            ok = False
        if s.total < MIN_REQUESTS:
            ok = False
            lines.append(f"{name}: too few requests ({s.total} < {MIN_REQUESTS}) for the result to mean anything")
    return Result("live", ok, lines)


def _selector(text):
    try:
        d = json.loads(text)
        return ",".join(f"{a}={b}" for a, b in d.items())
    except (json.JSONDecodeError, AttributeError):
        return text.strip() if "=" in (text or "") else ""


# --- your call ----------------------------------------------------------------------------------------------------

def load_docs(text):
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML is missing: the static and yourcall modes read rendered YAML with it. Install it in a "
                 "virtual environment: python3 -m venv $LABS/.venv && $LABS/.venv/bin/pip install pyyaml==6.0.2, "
                 "then source $LABS/.venv/bin/activate")
    for d in yaml.safe_load_all(text):
        if isinstance(d, dict):
            yield d


def _pod_spec(doc):
    kind = doc.get("kind")
    spec = doc.get("spec") or {}
    if kind == "Pod":
        return spec
    if kind == "CronJob":
        return ((((spec.get("jobTemplate") or {}).get("spec") or {}).get("template") or {}).get("spec")) or {}
    return ((spec.get("template") or {}).get("spec")) or {}


def service_findings(svc, docs):
    """Other services and the live check reach a service by its name: http://orders-api:8080, http://inventory-api:8081."""
    services = [d for d in docs if d.get("kind") == "Service"]
    named = [d for d in services if (d.get("metadata") or {}).get("name") == svc]
    if not named:
        have = ", ".join((d.get("metadata") or {}).get("name", "?") for d in services) or "none"
        return [f"no Service named {svc} when installed as release {svc} (rendered: {have}); "
                f"other services call it as http://{svc}:{SERVICE_PORT[svc]}"]
    ports = [p.get("port") for p in ((named[0].get("spec") or {}).get("ports") or [])]
    if SERVICE_PORT[svc] not in ports:
        return [f"Service {svc} does not expose port {SERVICE_PORT[svc]} (ports: {ports})"]
    return []


def spread_findings(docs):
    out = []
    for d in docs:
        if d.get("kind") != "Deployment":
            continue
        name = (d.get("metadata") or {}).get("name")
        labels = (((d.get("spec") or {}).get("template") or {}).get("metadata") or {}).get("labels") or {}
        rules = _pod_spec(d).get("topologySpreadConstraints") or []
        if not rules:
            out.append(f"Deployment/{name}: no topologySpreadConstraints")
            continue
        host = [r for r in rules if r.get("topologyKey") == "kubernetes.io/hostname"]
        if not host:
            out.append(f"Deployment/{name}: no spread over kubernetes.io/hostname (nodes); "
                       f"keys used: {[r.get('topologyKey') for r in rules]}")
            continue
        sel = ((host[0].get("labelSelector") or {}).get("matchLabels")) or {}
        if not sel or any(labels.get(k) != v for k, v in sel.items()):
            out.append(f"Deployment/{name}: the spread rule's labelSelector {sel} does not select its own pods {labels}")
    return out


def spread_guarantee(docs):
    """Say what the hostname spread rule promises: DoNotSchedule is a guarantee, ScheduleAnyway only a preference."""
    for d in docs:
        if d.get("kind") != "Deployment":
            continue
        for r in _pod_spec(d).get("topologySpreadConstraints") or []:
            if r.get("topologyKey") == "kubernetes.io/hostname":
                mode = r.get("whenUnsatisfiable", "DoNotSchedule")
                what = ("a guarantee: a pod stays Pending rather than break the spread" if mode == "DoNotSchedule"
                        else "a preference: when no other node has room, pods still share a node")
                return f"maxSkew {r.get('maxSkew')}, {mode}, {what}"
    return "no hostname rule"


def check_yourcall(repo, run=run_cmd, tools=None):
    tools = _tools(tools)
    if not tools.get("helm"):
        return Result("yourcall", False, ["helm not found"])
    lines, ok = [], True
    charts = find_charts(repo)
    for svc in SERVICES:
        chart = charts.get(svc)
        prod = values_files(chart)["prod"] if chart else None
        if not prod:
            ok = False
            lines.append(f"{svc}: no chart with values-prod.yaml")
            continue
        p = render(run, tools["helm"], svc, chart, prod)
        if p.returncode != 0:
            ok = False
            lines.append(f"{svc}: helm template failed: {p.stderr.strip()[:200]}")
            continue
        docs = list(load_docs(p.stdout))
        findings = spread_findings(docs)
        if findings:
            ok = False
            lines += [f"{svc}: {f}" for f in findings]
        else:
            lines.append(f"{svc}: prod pods spread across nodes ({spread_guarantee(docs)})")
    return Result("yourcall", ok, lines)


# --- the command line ---------------------------------------------------------------------------------------------

def report(results):
    all_ok = all(r.ok for r in results)
    for r in results:
        print(f"{r.name}: {'PASS' if r.ok else 'NOT yet'}")
        for l in r.lines:
            print(f"  {l}" if l.startswith("  ") else f"  - {l}")
    print(f"m6: {'PASS' if all_ok else 'NOT yet'}")
    return 0 if all_ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m checkers.m6.check", description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", nargs="?", choices=["static", "images", "live", "yourcall", "all"], default="all")
    ap.add_argument("--repo", default=".", help="your Northstar repository (default: the current folder)")
    ap.add_argument("--tag", default="0.1.0", help="image tag to read (default 0.1.0)")
    ap.add_argument("--context", default="kind-m6")
    ap.add_argument("--namespace", default="northstar")
    a = ap.parse_args(argv)
    images = {svc: f"northstar/{svc}:{a.tag}" for svc in SERVICES}
    if a.mode == "static":
        results = [check_static(a.repo)]
    elif a.mode == "images":
        results = [check_images(images, SIZE_LIMIT_MB)]
    elif a.mode == "live":
        results = [check_live(a.namespace, a.context)]
    elif a.mode == "yourcall":
        results = [check_yourcall(a.repo), check_static(a.repo)]
    else:
        results = [check_static(a.repo), check_images(images, SIZE_LIMIT_MB), check_live(a.namespace, a.context)]
    return report(results)


if __name__ == "__main__":
    sys.exit(main())
