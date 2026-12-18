"""M18 checker: the capstone. Route 1 points the skills pack at relay, an application it was not written for (a
webhook relay in TypeScript: an HTTP API and a queue worker on Redis), and judges each layer by its outcome, the way
Modules 6, 8, 9 and 10 judge Northstar. Route 2 checks the form of a filled template.

Route 1, one layer at a time (run from the labs repository; REPO is your relay repository, default ~/m18/relay):

  python3 -m checkers.m18.check chart --repo REPO
      Images and charts. Every Dockerfile ends as a numeric, non-root user and passes hadolint; every chart has
      values-dev.yaml and values-prod.yaml, passes helm lint with both, and its prod render passes kubeconform and
      the house policy (checkers/m18/policy: Module 6's rules, with the readiness probe and the preStop pause asked
      only of pods a Service sends traffic to). Then it RUNS what the prod render describes: each Deployment's
      container from its built image, with its command, environment and user, beside a scratch Redis, and calls
      every probe the way the kubelet would. A probe the process never answers means pods that never become Ready
      (or that are restarted forever). A liveness probe is called again with Redis stopped: it must still pass, or a
      Redis outage restarts every pod. Both processes (the api and the worker) must be deployed. Needs Docker.
  python3 -m checkers.m18.check observe --repo REPO [--prometheus URL] [--api URL] [--receiver-host HOST]
      Metrics, objectives and alerts, on the running Compose stack. observability/slo.toml is valid and the rules
      file is exactly what burn_rules.py generates (the copy in --pack, default ~/m18/pack); Prometheus scrapes both processes and has loaded the rules.
      Then it drives the relay: 20 deliveries to a receiver it runs (they must be counted), 10 to a target that
      fails until the worker stops retrying them (some objective must count errors: a 202 from the api is not a
      delivery), and 20 to a target that
      answers slowly (some gauge must show the backlog rise by 10 or more). About 3 to 5 minutes.
  python3 -m checkers.m18.check pipeline --repo REPO [--run]
      The workflow in .github/workflows/: a job per stage (build, unit, integration, SCA, SAST, secrets, image
      scan, release gate), named with its stage word; scanners from pinned images; nothing weakened
      (continue-on-error, || true, --exit-code 0); unit tests run the app's own tests (npm test); SAST rules for the
      app's language; a release gate that needs every stage and runs always. With --run it runs the jobs' steps
      on this machine (GitHub-only steps skipped and listed): on a copy of the committed tree (HEAD, as a checkout gets it), build, unit,
      SCA, SAST, secrets and image scan must pass; on a copy with a planted canary for each scanner (a vulnerable
      lodash in the lock file, a command built from input, a cloud key), each scanner must fail ON its canary.
      The record goes to REPO/.m18/pipeline.json; without --run the latest record for the same workflow is used.
  python3 -m checkers.m18.check gitops --repo REPO
      Offline: a chart renders an Argo Rollouts Rollout whose steps run an analysis before full weight; the
      AnalysisTemplate exists; every query selects the canary's pods; a traffic check with a minimum above 0 and a
      ratio check; nothing lets "no data" pass; the latest commit that changed deploy/ has "Blast radius:" and
      "Roll back:" lines.
  python3 -m checkers.m18.check scorecard --repo REPO
      One line per layer: chart, observe (from REPO/.m18/observe.json, the latest observe run), pipeline (from
      REPO/.m18/pipeline.json), gitops. A record made on another commit than HEAD counts as NOT yet: rerun observe
      (on a rebuilt stack) and pipeline --run after the last commit.

Route 2 and the endings (form only, never the content):

  python3 -m checkers.m18.check template --file agent.md      the one-page agent template
  python3 -m checkers.m18.check plan --file plan-30-days.md   the 30-day plan
  python3 -m checkers.m18.check contract --file contract.toml the operating contract, against Module 17's schema

It judges outcomes and never compares your files with an answer. Exit code 0 means pass.
"""
import argparse
import hashlib
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from checkers.m6.check import final_stage_user, is_numeric_non_root, parse_conftest
from checkers.m8.check import PATTERNS as STAGE_PATTERNS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
POLICY = HERE / "policy"
TOOLS_BIN = ROOT / ".tools" / "bin"
BURN_RULES = ROOT / "skills" / "observability-setup" / "scripts" / "burn_rules.py"
CONTRACT_PY = ROOT / "labs" / "m17" / "workspace" / "contract.py"
KUBERNETES_VERSION = "1.35.0"
REDIS_IMAGE = "redis:7.4-alpine"
CURL_IMAGE = "curlimages/curl:8.11.1"
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".tools", "dist", ".m18"}
PROCESSES = ("api", "worker")
REQUIRED_STAGES = ["build", "unit", "integration", "sca", "sast", "secrets", "image", "gate"]
SCANNERS = ["sca", "sast", "secrets"]
SAST_RULESETS = {  # rulesets that cover each language of the app
    "typescript": ("p/typescript", "p/javascript", "p/nodejs", "p/react", "p/default", "auto", "p/expressjs"),
}
PLACEHOLDER = "m18-check-placeholder"


@dataclass
class Result:
    name: str
    ok: bool
    lines: list = field(default_factory=list)


def report(r):
    print(f"{'PASS' if r.ok else 'NOT yet'}  {r.name}")
    for line in r.lines:
        print(f"        - {line}")
    return r.ok


def run_cmd(cmd, input=None, timeout=300, cwd=None, env=None):
    try:
        return subprocess.run(cmd, input=input, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env)
    except FileNotFoundError:
        return subprocess.CompletedProcess(cmd, 127, "", f"{cmd[0]}: not found")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"timed out after {timeout}s: {' '.join(map(str, cmd))}")


def find_tool(name):
    pinned = TOOLS_BIN / name
    if pinned.exists() and os.access(pinned, os.X_OK):
        return str(pinned)
    return shutil.which(name)


def load_docs(text):
    import yaml
    return [d for d in yaml.safe_load_all(text) if isinstance(d, dict)]


# --- which process a container runs -----------------------------------------------------------------------------

def process_of(cmd):
    """'api' or 'worker' from the command a container runs (relay's entry points), or None."""
    text = " ".join(str(x) for x in cmd or [])
    if re.search(r"worker", text):
        return "worker"
    if re.search(r"main-api|start:api|\bapi\.js\b", text):
        return "api"
    return None


def effective_command(container, image_info):
    """What the container runs: Kubernetes command/args over the image's ENTRYPOINT/CMD."""
    cfg = (image_info or {}).get("Config") or {}
    entry = container.get("command") or cfg.get("Entrypoint") or []
    if container.get("command"):
        args = container.get("args") or []
    else:
        args = container.get("args") or cfg.get("Cmd") or []
    return list(entry) + list(args)


# --- Services and probes ------------------------------------------------------------------------------------------

def workloads(docs):
    return [d for d in docs if d.get("kind") in ("Deployment", "StatefulSet", "Rollout")]


def pod_spec(w):
    return ((w.get("spec") or {}).get("template") or {}).get("spec") or {}


def pod_labels(w):
    return (((w.get("spec") or {}).get("template") or {}).get("metadata") or {}).get("labels") or {}


def served(w, services):
    labels = pod_labels(w)
    for s in services:
        sel = (s.get("spec") or {}).get("selector") or {}
        if sel and all(labels.get(k) == v for k, v in sel.items()):
            return True
    return False


def probe_target(probe, container):
    """(kind, port-or-command, path): kind is http, tcp, exec or grpc; a named port that the container does not
    declare resolves to None (the kubelet cannot resolve it either)."""
    def port_of(p):
        if isinstance(p, int) or (isinstance(p, str) and p.isdigit()):
            return int(p)
        for cp in container.get("ports") or []:
            if cp.get("name") == p:
                return cp.get("containerPort")
        return None
    if "httpGet" in probe:
        g = probe["httpGet"]
        return ("http", port_of(g.get("port")), g.get("path", "/"))
    if "tcpSocket" in probe:
        return ("tcp", port_of(probe["tcpSocket"].get("port")), None)
    if "exec" in probe:
        return ("exec", list(probe["exec"].get("command") or []), None)
    if "grpc" in probe:
        return ("grpc", probe["grpc"].get("port"), None)
    return ("none", None, None)


def describe_probe(target):
    kind, what, path = target
    if kind == "http":
        return f"httpGet :{what}{path}"
    if kind == "tcp":
        return f"tcpSocket :{what}"
    if kind == "exec":
        return "exec " + " ".join(what)[:60]
    return kind


def docker_run_args(container, pod, configmaps, network, name, redis_url):
    """docker run arguments for one container as its pod spec describes it. Secret values are not in the render:
    REDIS_URL points at the checker's Redis and any other secret gets a placeholder."""
    env = {}
    for ref in container.get("envFrom") or []:
        cm = (ref.get("configMapRef") or {}).get("name")
        if cm:
            env.update({k: str(v) for k, v in (configmaps.get(cm) or {}).items()})
    for e in container.get("env") or []:
        if "value" in e:
            env[e["name"]] = str(e["value"])
        elif "configMapKeyRef" in (e.get("valueFrom") or {}):
            ref = e["valueFrom"]["configMapKeyRef"]
            if ref.get("key") in (configmaps.get(ref.get("name")) or {}):
                env[e["name"]] = str(configmaps[ref["name"]][ref["key"]])
        elif "secretKeyRef" in (e.get("valueFrom") or {}):
            env[e["name"]] = PLACEHOLDER
    env["REDIS_URL"] = redis_url
    sc = {**(pod.get("securityContext") or {}), **(container.get("securityContext") or {})}
    args = ["run", "-d", "--network", network, "--name", name]
    if "runAsUser" in sc:
        args += ["--user", str(sc["runAsUser"]) + (f":{sc['runAsGroup']}" if "runAsGroup" in sc else "")]
    if sc.get("readOnlyRootFilesystem"):
        args += ["--read-only", "--tmpfs", "/tmp"]
    for k in sorted(env):
        args += ["-e", f"{k}={env[k]}"]
    cmd = list(container.get("command") or [])
    rest = list(container.get("args") or [])
    if cmd:
        args += ["--entrypoint", cmd[0]]
        rest = cmd[1:] + rest
    return args + [container["image"]] + rest


def judge_probes(results, processes, running, logs=None):
    """results: one dict per probe call; processes: workload name -> 'api'/'worker'; running: workload -> still up."""
    logs = logs or {}
    lines, good = [], True
    for p in PROCESSES:
        if p not in processes.values():
            good = False
            lines.append(f"no Deployment runs the {p} (its command or image runs main-{p}.js)")
    for w, up in running.items():
        if not up:
            good = False
            tail = (logs.get(w) or "").strip().splitlines()[-1:] or ["(no log)"]
            lines.append(f"{w}: the {processes.get(w)} process exited under the pod's settings: {tail[0][:200]}")
    for r in results:
        where = f"{r['workload']} ({r['process']}): {r['probe']} {r['desc']}"
        if not r["ok"]:
            good = False
            if r["probe"] == "livenessProbe":
                lines.append(f"{where} fails against the running process ({r.get('detail', '')}): the kubelet would "
                             "restart the pod again and again")
            else:
                lines.append(f"{where} never succeeds against the running process ({r.get('detail', '')}): the pod "
                             "would never be Ready, and a rolling update with maxUnavailable 0 would never finish")
        elif r["probe"] == "livenessProbe" and r.get("exited_without_redis"):
            lines.append(f"{where}: answered; with Redis down the process itself exits ({r['exited_without_redis'][:120]}), "
                         "so Kubernetes restarts it with back-off until Redis is back (the app's behaviour, not the probe's)")
        elif r["probe"] == "livenessProbe" and r.get("without_redis") is False:
            good = False
            lines.append(f"{where} passes, but fails while Redis is down: a Redis outage would restart every pod")
        else:
            extra = ", still passes with Redis down" if r.get("without_redis") else ""
            lines.append(f"{where}: answered{extra}")
    for w, p in processes.items():
        if not any(r["workload"] == w for r in results) and running.get(w):
            lines.append(f"{w} ({p}): no probes; the process stayed up")
    return good, lines


# --- Dockerfiles ----------------------------------------------------------------------------------------------------

def walk(repo):
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for f in sorted(filenames):
            yield Path(dirpath) / f


def find_dockerfiles(repo):
    return [p for p in walk(repo) if re.fullmatch(r"(?i)dockerfile(\.[\w.-]+)?|[\w.-]+\.dockerfile", p.name)]


def dockerfile_user_findings(paths, repo):
    if not paths:
        return ["no Dockerfile in the repository"]
    out = []
    for path in paths:
        rel = path.relative_to(repo).as_posix()
        user = final_stage_user(path.read_text())
        if not user or user.split(":")[0] in ("root", "0"):
            out.append(f"{rel}: the final stage runs as root (no USER, or USER root)")
        elif not is_numeric_non_root(user):
            out.append(f"{rel}: USER {user} is not a number; Kubernetes cannot verify runAsNonRoot against a name "
                       "(use the numeric id, for example 10001 or 65532:65532)")
    return out


# --- the chart layer --------------------------------------------------------------------------------------------------

def find_charts(repo):
    return [p.parent for p in walk(repo) if p.name == "Chart.yaml"]


def values_file(chart, env):
    for n in (f"values-{env}.yaml", f"values.{env}.yaml", f"values-{env}.yml"):
        if (chart / n).exists():
            return chart / n
    return None


def static_chart(repo, run, tools):
    lines, good, renders = [], True, []
    files = find_dockerfiles(repo)
    findings = dockerfile_user_findings(files, repo)
    if tools.get("hadolint"):
        for f in files:
            p = run([tools["hadolint"], "--no-color", str(f)])
            if p.returncode != 0:
                findings += [f"hadolint {f.relative_to(repo)}: {l.strip()}" for l in (p.stdout + p.stderr).splitlines() if l.strip()]
    if findings:
        good = False
        lines += findings
    else:
        lines.append(f"Dockerfiles ({', '.join(f.relative_to(repo).as_posix() for f in files)}): numeric non-root user"
                     + (", hadolint clean" if tools.get("hadolint") else ""))
    charts = find_charts(repo)
    if not charts:
        return False, lines + ["no chart (a folder with a Chart.yaml)"], []
    for chart in charts:
        rel = chart.relative_to(repo).as_posix()
        vals = {e: values_file(chart, e) for e in ("dev", "prod")}
        missing = [e for e, v in vals.items() if not v]
        if missing:
            good = False
            lines.append(f"{rel}: no values-{' or values-'.join(missing)}.yaml")
            continue
        bad = []
        for env, v in vals.items():
            p = run([tools["helm"], "lint", str(chart), "-f", str(v)])
            if p.returncode != 0:
                bad.append(f"{rel}: helm lint with values-{env}.yaml failed: "
                           + " | ".join(l for l in (p.stdout + p.stderr).splitlines() if "ERROR" in l or "Error" in l)[:300])
        if bad:
            good = False
            lines += bad
            continue
        name = chart.name
        p = run([tools["helm"], "template", name, str(chart), "-f", str(vals["prod"])])
        if p.returncode != 0:
            good = False
            lines.append(f"{rel}: helm template with prod values failed: {p.stderr.strip()[:300]}")
            continue
        renders.append(p.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / f"{name}-prod.yaml"
            out.write_text(p.stdout)
            notes = ["helm lint ok (dev, prod)"]
            if tools.get("kubeconform"):
                k = run([tools["kubeconform"], "-strict", "-summary", "-ignore-missing-schemas",
                         "-kubernetes-version", KUBERNETES_VERSION, str(out)])
                if k.returncode != 0:
                    good = False
                    lines.append(f"{rel}: kubeconform: {(k.stdout + k.stderr).strip()[:400]}")
                    continue
                notes.append("kubeconform ok")
            c = run([tools["conftest"], "test", "--combine", "--no-color", "-o", "json", "--policy", str(POLICY), str(out)])
            fails, warns = parse_conftest(c.stdout)
            if c.returncode != 0 and not fails:
                fails = [f"conftest failed: {(c.stderr or c.stdout).strip()[:300]}"]
        if fails:
            good = False
            lines.append(f"{rel}: {', '.join(notes)}; the house policy failed {len(fails)} rule(s)")
            lines += [f"  {f}" for f in fails]
        else:
            lines.append(f"{rel}: {', '.join(notes)}, house policy ok")
        lines += [f"  advice: {w}" for w in warns]
    return good, lines, renders


def call_probe(target, container_name, network, run):
    kind, what, path = target
    if kind == "http":
        if not what:
            return False, "its port name is not declared in the container's ports"
        p = run(["docker", "run", "--rm", "--network", network, CURL_IMAGE, "-s", "-o", "/dev/null", "-m", "2",
                 "-w", "%{http_code}", f"http://{container_name}:{what}{path}"], timeout=30)
        code = (p.stdout or "").strip()
        return code.isdigit() and 200 <= int(code) < 400, (f"HTTP {code}" if code and code != "000" else "no answer on that port")
    if kind == "tcp":
        if not what:
            return False, "its port name is not declared in the container's ports"
        p = run(["docker", "run", "--rm", "--network", network, "--entrypoint", "sh", CURL_IMAGE, "-c",
                 f"nc -z -w 2 {container_name} {what}"], timeout=30)
        return p.returncode == 0, "connection refused" if p.returncode else ""
    if kind == "exec":
        p = run(["docker", "exec", container_name] + what, timeout=30)
        return p.returncode == 0, (p.stderr or p.stdout or f"exit {p.returncode}").strip().splitlines()[-1][:120] if p.returncode else ""
    return False, f"{kind} probes are not run by this checker"


def live_probes(renders, run=run_cmd, sleep=time.sleep, tries=10):
    docs = [d for text in renders for d in load_docs(text)]
    configmaps = {(d.get("metadata") or {}).get("name"): d.get("data") or {} for d in docs if d.get("kind") == "ConfigMap"}
    tag = f"m18-check-{os.getpid()}"
    net, redis = tag, f"{tag}-redis"
    results, processes, running, logs, started = [], {}, {}, {}, []
    images = {}
    for w in workloads(docs):
        for c in pod_spec(w).get("containers") or []:
            if c.get("image") not in images:
                p = run(["docker", "image", "inspect", c.get("image", "")])
                images[c.get("image")] = json.loads(p.stdout)[0] if p.returncode == 0 else None
    missing = sorted(i for i, info in images.items() if info is None)
    if missing:
        return False, [f"image {i} is not built on this machine (docker image inspect found nothing)" for i in missing]
    run(["docker", "network", "create", net])
    try:
        p = run(["docker", "run", "-d", "--network", net, "--name", redis, REDIS_IMAGE])
        if p.returncode != 0:
            return False, [f"could not start a scratch Redis: {p.stderr.strip()[:200]}"]
        started.append(redis)
        for w in workloads(docs):
            wname = (w.get("metadata") or {}).get("name", "?")
            for c in pod_spec(w).get("containers") or []:
                proc = process_of(effective_command(c, images[c["image"]]))
                if proc:
                    processes[wname] = proc
                cname = f"{tag}-{wname}-{c.get('name', 'c')}"
                p = run(["docker"] + docker_run_args(c, pod_spec(w), configmaps, net, cname, f"redis://{redis}:6379"))
                if p.returncode != 0:
                    running[wname] = False
                    logs[wname] = p.stderr
                    continue
                started.append(cname)
                delay = max(int(((c.get(k) or {}).get("initialDelaySeconds") or 0)) for k in ("readinessProbe", "livenessProbe", "startupProbe"))
                sleep(min(max(delay, 3), 10))
                for kind in ("startupProbe", "readinessProbe", "livenessProbe"):
                    if not c.get(kind):
                        continue
                    target = probe_target(c[kind], c)
                    ok, detail = False, ""
                    for _ in range(tries):
                        ok, detail = call_probe(target, cname, net, run)
                        if ok:
                            break
                        sleep(1)
                    results.append({"workload": wname, "process": proc or "?", "probe": kind, "desc": describe_probe(target),
                                    "ok": ok, "detail": detail if not ok else "", "container": cname, "target": target})
                state = run(["docker", "inspect", "-f", "{{.State.Running}}", cname])
                running[wname] = state.stdout.strip() == "true"
                if not running[wname]:
                    logs[wname] = run(["docker", "logs", "--tail", "5", cname]).stderr
        # liveness must not follow Redis
        live = [r for r in results if r["probe"] == "livenessProbe" and r["ok"]]
        if live:
            run(["docker", "stop", "-t", "1", redis])
            sleep(6)
            for r in live:
                ok, _ = call_probe(r["target"], r["container"], net, run)
                r["without_redis"] = ok
                if not ok and run(["docker", "inspect", "-f", "{{.State.Running}}", r["container"]]).stdout.strip() != "true":
                    out = run(["docker", "logs", "--tail", "40", r["container"]])
                    errs = [l.strip() for l in (out.stdout + out.stderr).splitlines() if re.match(r"\s*\w*Error\b", l)]
                    r["exited_without_redis"] = errs[-1] if errs else "exited"
    finally:
        for name in reversed(started):
            run(["docker", "rm", "-f", name])
        run(["docker", "network", "rm", net])
    return judge_probes(results, processes, running, logs)


def check_chart(repo, run=run_cmd, tools=None, live=True):
    tools = tools if tools is not None else {t: find_tool(t) for t in ("helm", "conftest", "kubeconform", "hadolint")}
    missing = [t for t in ("helm", "conftest") if not tools.get(t)]
    if missing:
        return Result("chart", False, [f"{t} not found: install the pinned tools with checkers/m6/tools.sh" for t in missing])
    good, lines, renders = static_chart(Path(repo), run, tools)
    if renders and live:
        ok, more = live_probes(renders, run)
        good = good and ok
        lines += ["the prod render, run on this machine:"] + [f"  {l}" for l in more]
    return Result("chart", good, lines)


# --- the observability layer -----------------------------------------------------------------------------------------

def objective_metrics(spec):
    out = {}
    for slo in spec.get("slo", []):
        names = set()
        for key in ("total", "errors", "good"):
            m = re.match(r"\s*([a-zA-Z_:][\w:]*)", slo.get(key, "") or "")
            if m:
                names.add(m.group(1))
        out[slo["name"]] = names
    return out


RUNTIME_PREFIXES = ("process_", "nodejs_", "go_", "prometheus_", "scrape_")


def gauges_that_rose(meta, before, after, at_least):
    out = {}
    for (metric, labels), value in after.items():
        if not any(m.get("type") == "gauge" for m in meta.get(metric, [])) or metric.startswith(RUNTIME_PREFIXES):
            continue
        rise = value - before.get((metric, labels), 0)
        if rise >= at_least:
            out[metric + (f"{{{labels}}}" if labels else "")] = value
    return out


def judge_observe(ph):
    lines, good = [], True
    for job, up in sorted(ph["scraped"].items()):
        if not up:
            good = False
            lines.append(f"{job}: the scrape target is down")
    if len([j for j, up in ph["scraped"].items() if up]) < 2:
        good = False
        lines.append("fewer than two scrape jobs up: both processes (the api and the worker) must be measured")
    else:
        lines.append("scraped and up: " + ", ".join(j for j, up in sorted(ph["scraped"].items()) if up))
    missing = [a for a in ph["rules_expected"] if a not in ph["rules_loaded"]]
    if missing:
        good = False
        lines.append("rules not loaded in Prometheus: " + ", ".join(missing))
    else:
        lines.append(f"{len(ph['rules_expected'])} generated alert(s) loaded in Prometheus")
    rec = ph["receiver"]
    counted = [n for n, o in ph["objectives"].items() if o.get("good_total", 0) > 0]
    if not counted:
        good = False
        lines.append(f"{rec.get('good', 0)} deliveries reached the receiver and no objective counted them")
    erred = [n for n, o in ph["objectives"].items() if o.get("fail_errors", 0) > 0]
    for n, o in ph["objectives"].items():
        if n not in erred:
            lines.append(f"{n}: counted {o.get('good_total', 0):g} while deliveries succeeded, and no error while "
                         f"{rec.get('failed', 0)} attempts failed at the target")
    if not erred:
        good = False
        lines.append("no objective counted the failed deliveries: the api answered 202 for each, and an objective "
                     "on the api cannot see a delivery fail")
    else:
        lines += [f"{n}: counted {ph['objectives'][n]['good_total']:g} deliveries, then "
                  f"{ph['objectives'][n]['fail_errors']:g} errors while the target failed" for n in erred]
    if ph["backlog"]:
        lines.append("backlog visible: " + ", ".join(f"{k} reached {v:g}" for k, v in ph["backlog"].items()))
    else:
        good = False
        lines.append("backlog: no gauge rose by 10 or more while 20 deliveries waited for a slow target: the queue "
                     "depth (or the age of the oldest delivery) is not measured")
    return good, lines


class Receiver:
    """A target for deliveries on this machine: mode 'ok' answers 204, 'fail' 503, 'slow' 204 after a pause."""

    def __init__(self, slow_seconds=4.0):
        self.mode, self.slow = "ok", slow_seconds
        self.counts = {"ok": 0, "fail": 0, "slow": 0}
        rec = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("content-length") or 0))
                mode = rec.mode
                rec.counts[mode] += 1
                if mode == "slow":
                    time.sleep(rec.slow)
                self.send_response(503 if mode == "fail" else 204)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("0.0.0.0", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


def http_json(url, data=None, timeout=10):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"content-type": "application/json"}, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
        return r.status, json.loads(body) if body else None


def promql(prom, q):
    _, out = http_json(f"{prom}/api/v1/query?" + urllib.parse.urlencode({"query": q}))
    return out["data"]["result"]


def series_values(prom, metrics):
    out = {}
    for m in metrics:
        for r in promql(prom, m):
            labels = ",".join(f'{k}="{v}"' for k, v in sorted(r["metric"].items()) if k not in ("__name__", "job", "instance"))
            out[(m, labels)] = float(r["value"][1])
    return out


def burn_rules_script(pack):
    """The pack's own burn_rules.py (the copy that generated the rules), else this checkout's."""
    mine = Path(pack).expanduser() / "observability-setup" / "scripts" / "burn_rules.py"
    return mine if mine.exists() else BURN_RULES


def static_observe(repo, run=run_cmd, pack=None):
    slo, rules = Path(repo) / "observability" / "slo.toml", Path(repo) / "observability" / "prometheus" / "rules" / "slo.yml"
    if not slo.exists():
        return False, ["no observability/slo.toml"], None
    script = burn_rules_script(pack) if pack else BURN_RULES
    p = run([sys.executable, str(script), "check", str(slo), str(rules)], cwd=str(repo))
    if p.returncode != 0:
        return False, [f"burn_rules.py check: {(p.stdout + p.stderr).strip()[:300]}"], None
    spec = tomllib.loads(slo.read_text())
    alerts = re.findall(r"(?m)^\s*-?\s*alert:\s*(\S+)", rules.read_text())
    return True, [f"slo.toml: {len(spec['slo'])} objective(s), the rules are what burn_rules.py generates"], (spec, alerts)


def check_observe(repo, prom, api, receiver_host, sleep=time.sleep, scrape_wait=15, pack=None):
    good, lines, data = static_observe(repo, pack=pack)
    if not good:
        return Result("observe", False, lines)
    spec, alerts = data
    try:
        targets = http_json(f"{prom}/api/v1/targets")[1]["data"]["activeTargets"]
        groups = http_json(f"{prom}/api/v1/rules")[1]["data"]["groups"]
        meta = http_json(f"{prom}/api/v1/metadata")[1]["data"]
        http_json(f"{api}/healthz")
    except Exception as e:
        return Result("observe", False, lines + [f"cannot reach Prometheus at {prom} or the api at {api}: {e}"])
    scraped = {}
    for t in targets:
        job = t["labels"].get("job")
        if job in ("prometheus", "alertmanager", "grafana"):
            continue
        scraped[job] = scraped.get(job, 0) or int(t.get("health") == "up")
    loaded = [r.get("name") for g in groups for r in g.get("rules", []) if r.get("type") == "alerting"]
    metrics = sorted({m for names in objective_metrics(spec).values() for m in names})
    gauges = sorted(m for m, info in meta.items() if any(i.get("type") == "gauge" for i in info)
                    and not m.startswith(RUNTIME_PREFIXES))
    rec = Receiver()
    url = f"http://{receiver_host}:{rec.port}/hook"
    objectives = {s["name"]: {} for s in spec["slo"]}

    def objective_sums():
        out = {}
        for s in spec["slo"]:
            vals = {}
            for key in ("total", "errors"):
                if s.get(key):
                    r = promql(prom, f"sum({s[key]})")
                    vals[key] = float(r[0]["value"][1]) if r else 0.0
            out[s["name"]] = vals
        return out

    def send(n):
        for i in range(n):
            http_json(f"{api}/deliveries", {"url": url, "payload": {"m18": i}})

    def wait_quiet(count, quiet, seconds):
        end, last, since = time.time() + seconds, -1, time.time()
        while time.time() < end:
            n = count()
            if n != last:
                last, since = n, time.time()
            elif n > 0 and time.time() - since >= quiet:
                return
            sleep(1)

    def wait_for(fn, seconds):
        end = time.time() + seconds
        while time.time() < end and not fn():
            sleep(1)

    try:
        before = objective_sums()
        rec.mode = "ok"
        send(20)
        wait_for(lambda: rec.counts["ok"] >= 20, 60)
        sleep(scrape_wait)
        after_ok = objective_sums()
        rec.mode = "fail"
        send(10)
        wait_quiet(lambda: rec.counts["fail"], 10, 180)  # every attempt made: the retries have run out
        sleep(scrape_wait)
        after_fail = objective_sums()
        for n in objectives:
            objectives[n] = {"good_total": after_ok[n].get("total", 0) - before[n].get("total", 0),
                             "fail_errors": after_fail[n].get("errors", 0) - after_ok[n].get("errors", 0)}
        rec.mode = "slow"
        g_before = series_values(prom, gauges)
        send(20)
        sleep(scrape_wait)
        g_after = series_values(prom, gauges)
        backlog = gauges_that_rose(meta, g_before, g_after, at_least=10)
    finally:
        rec.mode = "ok"
        rec.close()
    ok, more = judge_observe({"scraped": scraped, "rules_loaded": loaded, "rules_expected": alerts,
                              "objectives": objectives, "receiver": {"good": rec.counts["ok"], "failed": rec.counts["fail"]},
                              "backlog": backlog})
    return Result("observe", good and ok, lines + more)


# --- the pipeline layer --------------------------------------------------------------------------------------------

class CannotRunLocally(Exception):
    pass


EVENT = "push"  # a local run is judged as a push to a branch


def eval_expr(expr, failed=False):
    """A GitHub Actions expression, evaluated for a push: event_name, status functions, ==, !=, &&, ||, !, ( )."""
    e = expr.strip()
    if e.startswith("${{") and e.endswith("}}"):
        e = e[3:-2].strip()
    if re.search(r"\b(secrets|vars|steps|needs|matrix|inputs|github\.(?!event_name\b))", e):
        raise CannotRunLocally(e)
    e = e.replace("github.event_name", repr(EVENT))
    e = re.sub(r"\balways\(\)", "True", e)
    e = re.sub(r"\bsuccess\(\)", "(not FAILED)", e)
    e = re.sub(r"\bfailure\(\)", "FAILED", e)
    e = re.sub(r"\bcancelled\(\)", "False", e)
    e = e.replace("&&", " and ").replace("||", " or ")
    e = re.sub(r"!(?!=)", " not ", e)
    if re.search(r"[^\w\s'()=!<>.\-/]", e):
        raise CannotRunLocally(expr)
    return eval(e, {"__builtins__": {}}, {"FAILED": failed, "True": True, "False": False})


def step_runs(cond, failed):
    """Whether a step with this `if:` runs after earlier steps did (failed=True) or did not fail. A step with no
    `if:` runs only while nothing has failed, as on GitHub."""
    if cond is None:
        return not failed
    text = str(cond)
    has_status = re.search(r"\b(always|success|failure|cancelled)\(\)", text)
    ok = bool(eval_expr(text, failed))
    return ok if has_status else (ok and not failed)


def fill(text, env, workspace):
    def sub(m):
        expr = m.group(1).strip()
        if expr.startswith("env."):
            return env.get(expr[4:], "")
        if expr == "github.workspace":
            return workspace
        if expr in ("github.sha", "github.run_id"):
            return "local"
        val = eval_expr(expr)
        return str(val).lower() if isinstance(val, bool) else str(val)
    return re.sub(r"\$\{\{(.*?)\}\}", sub, text)


def free_port():
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


def service_plan(services, free_port=free_port):
    """Job services, each with its published ports moved to free local ports (a fixed port such as 6379 may belong
    to something else on this machine)."""
    plan = []
    for name, svc in (services or {}).items():
        maps = {}
        for spec in svc.get("ports") or []:
            host, _, ctr = str(spec).rpartition(":")
            maps[int(host or ctr)] = (free_port(), int(ctr))
        plan.append({"name": name, "image": svc.get("image"), "maps": maps})
    return plan


def move_ports(text, plan):
    for svc in plan:
        for old, (new, _) in svc["maps"].items():
            text = re.sub(rf"(127\.0\.0\.1|localhost):{old}(?!\d)", rf"\g<1>:{new}", text)
    return text


def stage_of(name):
    for stage, rx in STAGE_PATTERNS:
        if re.search(rx, name or "", re.I):
            return stage
    return None


def load_workflows(repo):
    import yaml
    out = []
    for f in sorted((Path(repo) / ".github" / "workflows").glob("*.y*ml")):
        data = yaml.safe_load(f.read_text()) or {}
        out.append((f, data))
    return out


def jobs_by_stage(workflows):
    by = {}
    for f, wf in workflows:
        for jid, job in (wf.get("jobs") or {}).items():
            st = stage_of(job.get("name") or jid)
            if st:
                by.setdefault(st, []).append((jid, job, wf, f))
    return by


def job_text(job):
    return "\n".join(str(s.get("run", "")) for s in job.get("steps") or [])


def check_pipeline_static(repo, languages=("typescript",)):
    wfs = load_workflows(repo)
    if not wfs:
        return False, ["no workflow in .github/workflows/"]
    lines, good = [], True
    by = jobs_by_stage(wfs)
    missing = [s for s in REQUIRED_STAGES if s not in by]
    if missing:
        good = False
        lines.append("no job for: " + ", ".join(missing) + " (jobs are found by the stage word in their name)")
    raw = "\n".join(f.read_text() for f, _ in wfs)
    if re.search(r"(?m)^\s*continue-on-error:\s*true", raw):
        good = False
        lines.append("a job or step has continue-on-error: true: a failing check would not fail the run")
    for line in raw.splitlines():
        if re.search(r"(trivy|semgrep|gitleaks|detect-secrets|zap|TRIVY|SEMGREP|GITLEAKS).*\|\|\s*true", line):
            good = False
            lines.append(f"a scanner's failure is swallowed (|| true): {line.strip()[:100]}")
        if "--exit-code 0" in line:
            good = False
            lines.append(f"a scanner runs with --exit-code 0, so it never fails: {line.strip()[:100]}")
    images = re.findall(r"(?m)^\s*\w+_IMAGE:\s*(\S+)", raw) + re.findall(r"docker run[^\n]*?\s((?:[\w.-]+/)+(?:trivy|semgrep|gitleaks|zaproxy)[\w./-]*(?::\S+)?)", raw)
    for img in images:
        if ":" not in img.split("/")[-1] or img.endswith(":latest"):
            good = False
            lines.append(f"scanner image {img} is not pinned to a version")
    for jid, job, _, _ in by.get("unit", []):
        t = job_text(job)
        if not re.search(r"npm (run )?test|npm t\b|node --test", t):
            good = False
            lines.append(f"unit job {jid} does not run the app's own tests (npm test)")
    for jid, job, wf, _ in by.get("sast", []):
        t = fill_loose(job_text(job), wf)
        rulesets = set(re.findall(r"--config[ =](\S+)", t))
        for lang in languages:
            if not rulesets & set(SAST_RULESETS.get(lang, ())):
                good = False
                lines.append(f"SAST job {jid} runs {', '.join(sorted(rulesets)) or 'no ruleset'}: none covers {lang}, "
                             "the language of this app, so it can pass without reading the code")
    gates = by.get("gate", [])
    for jid, job, _, _ in gates:
        needs = job.get("needs") or []
        needs = [needs] if isinstance(needs, str) else needs
        stage_jobs = {j for s, js in by.items() if s != "gate" for j, *_ in js}
        left = sorted(stage_jobs - set(needs))
        if left:
            good = False
            lines.append(f"release gate {jid} does not need: {', '.join(left)} (stages {', '.join(sorted({stage_of(by_name(by, j)) for j in left}))})")
        if "always()" not in str(job.get("if", "")):
            good = False
            lines.append(f"release gate {jid} has no `if: always()`: when a stage fails it is skipped, not red")
    if good:
        lines.append("stages: " + ", ".join(f"{s} ({', '.join(j for j, *_ in by[s])})" for s in REQUIRED_STAGES if s in by)
                     + ("; dast " + ", ".join(j for j, *_ in by["dast"]) if "dast" in by else "; no DAST job (not required here)"))
    return good, lines


def by_name(by, jid):
    for s, js in by.items():
        for j, job, *_ in js:
            if j == jid:
                return job.get("name") or jid
    return jid


def fill_loose(text, wf):
    return re.sub(r"\$\{\{\s*env\.(\w+)\s*\}\}", lambda m: str((wf.get("env") or {}).get(m.group(1), "")), text)


def judge_canaries(runs):
    lines, good = [], True
    for st in ("build", "unit") + tuple(SCANNERS) + ("image",):
        if st not in runs["clean"]:
            continue
        rc = runs["clean"][st]
        if rc != 0:
            good = False
            lines.append(f"{st}: red on the repository as it is (exit {rc}); read why before anything else")
    for st in SCANNERS:
        rc = runs["canary"].get(st)
        if rc is None:
            good = False
            lines.append(f"{st}: not run on the canary copy")
        elif rc == 0:
            good = False
            lines.append(f"{st}: stayed green with its canary planted: this stage cannot catch what it exists for")
        elif not runs["found"].get(st):
            good = False
            lines.append(f"{st}: red, but not on the canary (its log does not name it): a crash is not a finding")
        else:
            lines.append(f"{st}: red on its canary, green on the repository as it is")
    if good:
        lines.insert(0, "green on the repository as it is: " + ", ".join(s for s in runs["clean"]))
    return good, lines


CANARY_EVIDENCE = {
    "sca": r"(?i)lodash.*(CVE-|GHSA-)|(CVE-|GHSA-).*lodash",
    "sast": r"m18-canary\.ts",
    "secrets": r"m18-canary-settings\.ts",
}


def plant_canaries(copy):
    """A finding each scanner exists to catch, in a scratch copy only. Built at run time: none is stored in a file."""
    lock = copy / "package-lock.json"
    if lock.exists():
        data = json.loads(lock.read_text())
        data.setdefault("packages", {})["node_modules/lodash"] = {"version": "4.17.15", "license": "MIT",
                                                                  "resolved": "https://registry.npmjs.org/lodash/-/lodash-4.17.15.tgz"}
        lock.write_text(json.dumps(data, indent=2))
    (copy / "src").mkdir(exist_ok=True)
    (copy / "src" / "m18-canary.ts").write_text(  # an Express handler that evaluates request input
        'import express from "express";\n'
        'const app = express();\n'
        'app.get("/m18-canary", (req, res) => {\n'
        '  res.send(String(eval(String(req.query.expr))));\n'
        '});\n'
        'app.listen(9999);\n')
    b32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
    digest = hashlib.sha256(str(time.time()).encode()).digest()
    key = "AK" + "IA" + "".join(b32[b % 32] for b in digest[:16])  # the alphabet of a real access key id
    secret = hashlib.sha256(key.encode()).hexdigest()[:40]
    (copy / "src" / "m18-canary-settings.ts").write_text(
        f'export const awsAccessKeyId = "{key}";\nexport const awsSecretAccessKey = "{secret}";\n')


def run_job(job, wf, workdir, run, log, start_services=True):
    """Run a job's `run:` steps here. `uses:` steps are skipped and listed, except actions/setup-python, which
    becomes a venv inside the scratch copy so nothing is installed into this machine's Python. Job services start
    on free local ports, and the steps' text is rewritten to match."""
    env = {**os.environ, **{k: str(v) for k, v in (wf.get("env") or {}).items()}, **{k: str(v) for k, v in (job.get("env") or {}).items()}}
    plan = service_plan(job.get("services")) if start_services else []
    started, out, skipped, failed, rc = [], [], [], False, 0
    try:
        for i, svc in enumerate(plan):
            name = f"m18-ci-{os.getpid()}-{svc['name']}-{i}"
            ports = [a for new, ctr in svc["maps"].values() for a in ("-p", f"127.0.0.1:{new}:{ctr}")]
            p = run(["docker", "run", "-d", "--rm", "--name", name] + ports + [svc["image"]])
            if p.returncode == 0:
                started.append(name)
        if started:
            time.sleep(3)
        for k in list(env):
            env[k] = move_ports(fill(env[k], env, str(workdir)), plan) if "${{" in env[k] else env[k]
        for step in job.get("steps") or []:
            if "uses" in step:
                if step["uses"].startswith("actions/setup-python"):
                    venv = workdir / ".ci-venv"
                    run([sys.executable, "-m", "venv", str(venv)])
                    env["PATH"] = f"{venv / 'bin'}:{env.get('PATH', '')}"
                    skipped.append(f"{step['uses']} (a venv in the scratch copy)")
                else:
                    skipped.append(step["uses"])
                continue
            try:
                if not step_runs(step.get("if"), failed):
                    continue
                script = move_ports(fill(str(step.get("run", "")), env, str(workdir)), plan)
                senv = {**env, **{k: move_ports(fill(str(v), env, str(workdir)), plan) for k, v in (step.get("env") or {}).items()}}
            except CannotRunLocally as e:
                out.append(f"cannot run locally: ${{{{ {e} }}}}")
                failed, rc = True, 125
                continue
            wd = workdir / (step.get("working-directory") or ((job.get("defaults") or {}).get("run") or {}).get("working-directory") or ".")
            p = run(["bash", "-eo", "pipefail", "-c", script], cwd=str(wd), env=senv, timeout=900)
            out.append(f"$ {script.strip()[:200]}\n{p.stdout}{p.stderr}")
            if p.returncode != 0 and not failed:
                failed, rc = True, p.returncode
    finally:
        for name in started:
            run(["docker", "rm", "-f", name])
    log.write("\n".join(out))
    return rc, "\n".join(out), skipped


def checkout_copy(repo, dest):
    """What a GitHub job checks out: the committed tree of HEAD, without ignored or untracked files (a local
    `.secrets/` folder must not reach the scanners). A folder that is not a Git repository is copied as it is."""
    dest = Path(dest)
    dest.mkdir(parents=True)
    arch = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", "HEAD"], capture_output=True)
    if arch.returncode == 0:
        subprocess.run(["tar", "-x", "-C", str(dest)], input=arch.stdout, check=True)
    else:
        shutil.rmtree(dest)
        shutil.copytree(repo, dest, ignore=shutil.ignore_patterns("node_modules", ".m18", "dist", ".git", ".secrets"))


def scratch_parent(repo):
    """Where the scratch copies go: inside the repository folder, because Docker on macOS shares the home folder
    with containers and not the system temp folder (a scanner mounting a copy there sees an empty folder)."""
    return Path(repo) / ".m18"


def check_pipeline_run(repo, run=run_cmd):
    repo = Path(repo)
    wfs = load_workflows(repo)
    by = jobs_by_stage(wfs)
    record = {"workflow": workflow_hash(repo), "commit": head(repo), "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "clean": {}, "canary": {}, "found": {}, "skipped": [], "not_run": []}
    logdir = repo / ".m18" / "pipeline-logs"
    logdir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ci-", dir=scratch_parent(repo)) as tmp:
        artifacts = []  # files the build job saved (images.tar), handed to later jobs as GitHub's artifacts are
        for label in ("clean", "canary"):
            order = ["build", "unit", "sca", "sast", "secrets", "image"] if label == "clean" else SCANNERS
            for st in order:
                for jid, job, wf, _ in by.get(st, [])[:1]:
                    copy = Path(tmp) / f"{label}-{st}"  # a fresh checkout per job, as on GitHub
                    checkout_copy(repo, copy)
                    if label == "canary":
                        plant_canaries(copy)
                    for a in artifacts:
                        shutil.copy2(a, copy / a.name)
                    with open(logdir / f"{label}-{st}.log", "w") as log:
                        rc, out, skipped = run_job(job, wf, copy, run, log)
                    record[label][st] = rc
                    record["skipped"] += [f"{jid}: {s}" for s in skipped]
                    if label == "canary":
                        record["found"][st] = bool(re.search(CANARY_EVIDENCE[st], out))
                    if st == "build":
                        artifacts = sorted(copy.glob("*.tar"))
    record["not_run"] = [s for s in ("integration", "dast", "gate") if s in by]
    record["skipped"] = sorted(set(record["skipped"]))
    (repo / ".m18" / "pipeline.json").write_text(json.dumps(record, indent=2))
    return record


def workflow_hash(repo):
    h = hashlib.sha256()
    for f in sorted((Path(repo) / ".github" / "workflows").glob("*.y*ml")):
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


def check_pipeline(repo, do_run=False, run=run_cmd):
    good, lines = check_pipeline_static(repo)
    rec_path = Path(repo) / ".m18" / "pipeline.json"
    if do_run and good:
        rec = check_pipeline_run(repo, run)
    elif rec_path.exists():
        rec = json.loads(rec_path.read_text())
        if rec.get("workflow") != workflow_hash(repo):
            return Result("pipeline", False, lines + ["the workflow changed since the last local run: run with --run"])
        if rec.get("commit") and rec["commit"] != head(repo):
            return Result("pipeline", False, lines + [f"the last local run judged commit {rec['commit'][:7]}, not the "
                                                      "current one: run with --run"])
    else:
        return Result("pipeline", False, lines + ["not run on this machine yet: run with --run"])
    ok, more = judge_canaries(rec)
    more.append(f"run locally at {rec['time']}; GitHub-only steps skipped: {', '.join(sorted({s.split(': ')[1] for s in rec['skipped']})) or 'none'}; "
                f"not run here: {', '.join(rec['not_run']) or 'none'}")
    return Result("pipeline", good and ok, lines + more)


# --- the GitOps layer -----------------------------------------------------------------------------------------------

NO_DATA = [(re.compile(r"isNaN\s*\("), "isNaN(...)"), (re.compile(r"len\(result\)\s*==\s*0\s*\|\|"), "len(result) == 0 ||")]
CANARY_HASH = "rollouts_pod_template_hash"


def judge_gitops(docs, commits):
    lines, good = [], True
    rollouts = [d for d in docs if d.get("kind") == "Rollout"]
    templates = {(d.get("metadata") or {}).get("name"): d for d in docs if d.get("kind") == "AnalysisTemplate"}
    if not rollouts:
        good = False
        lines.append("no Argo Rollouts Rollout in the dev render: a Deployment has no canary and no analysis")
    for ro in rollouts:
        rname = ro["metadata"]["name"]
        steps = (((ro.get("spec") or {}).get("strategy") or {}).get("canary") or {}).get("steps") or []
        weight, analysed, names = 0, False, []
        for s in steps:
            weight = s.get("setWeight", weight)
            if "analysis" in s:
                names += [t.get("templateName") for t in s["analysis"].get("templates", [])]
                analysed = analysed or 0 < weight < 100
        if not analysed:
            good = False
            lines.append(f"{rname}: no analysis step while only part of the pods run the new version")
        for n in names:
            t = templates.get(n)
            if not t:
                good = False
                lines.append(f"{rname}: names the AnalysisTemplate {n}, which is not rendered")
                continue
            traffic = ratio = None
            for m in (t.get("spec") or {}).get("metrics") or []:
                q = ((m.get("provider") or {}).get("prometheus") or {}).get("query", "")
                cond = f"{m.get('successCondition', '')} {m.get('failureCondition', '')}"
                if CANARY_HASH not in q:
                    good = False
                    lines.append(f"{n}/{m.get('name')}: the query does not select the canary's pods ({CANARY_HASH})")
                for rx, what in NO_DATA:
                    if rx.search(cond):
                        good = False
                        lines.append(f"{n}/{m.get('name')}: {what} lets no data pass: a canary that did nothing would be promoted")
                if re.search(r"or\s+vector\(\s*0\s*\)", q) and "/" in q:
                    good = False
                    lines.append(f"{n}/{m.get('name')}: 'or vector(0)' turns no data into no errors")
                if re.search(r"result\[0\]\s*>=?\s*[0-9.]*[1-9]", m.get("successCondition", "")):
                    traffic = m
                elif re.search(r"result\[0\]\s*<", m.get("successCondition", "")) and "/" in q:
                    ratio = m
            if not traffic:
                good = False
                lines.append(f"{n}: no traffic check with a minimum above 0: a canary that processed nothing passes")
            if not ratio:
                good = False
                lines.append(f"{n}: no ratio check (failures over total, under a line)")
            if traffic and ratio:
                lines.append(f"{rname}: canary judged by {n}: {traffic['name']} ({traffic['successCondition']}), "
                             f"{ratio['name']} ({ratio['successCondition']})")
    if not commits:
        good = False
        lines.append("no commit has changed deploy/ yet")
    else:
        sha, subject, body = commits[0]
        missing = [k for k in ("Blast radius:", "Roll back:") if k.lower() not in body.lower()]
        if missing:
            good = False
            lines.append(f"{sha[:7]} {subject}: no {' and no '.join(missing)} line in the latest change to deploy/")
        else:
            lines.append(f"{sha[:7]} {subject}: has a blast radius and a roll back")
    return good, lines


def check_gitops(repo, run=run_cmd):
    repo = Path(repo)
    helm = find_tool("helm")
    docs = []
    for chart in find_charts(repo):
        v = values_file(chart, "dev")
        p = run([helm, "template", chart.name, str(chart)] + (["-f", str(v)] if v else []))
        if p.returncode != 0:
            return Result("gitops", False, [f"{chart.relative_to(repo)}: helm template failed: {p.stderr.strip()[:300]}"])
        docs += load_docs(p.stdout)
    log = run(["git", "-C", str(repo), "log", "--no-merges", "-n", "1", "--format=%H%x1f%s%x1f%b%x1e", "--", "deploy"])
    commits = [tuple(e.strip("\n").split("\x1f")) for e in log.stdout.split("\x1e") if e.strip()]
    good, lines = judge_gitops(docs, commits)
    return Result("gitops", good, lines)


# --- route 2 and the endings ------------------------------------------------------------------------------------------

def sections(text):
    out, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"##\s+(.+?)\s*$", line)
        if m:
            cur = m.group(1)
            out[cur] = ""
        elif cur:
            out[cur] += line + "\n"
    return out


PLACEHOLDER_RX = r"<[A-Za-z][^<>]* [^<>]*>"  # "<the level>", "<What job it does ...>"; not "<WORKER_ID>"


def _form(text, required, checks):
    secs = sections(text)
    lines = []
    for name in required:
        body = secs.get(name, "").strip()
        if name not in secs:
            lines.append(f"no '## {name}' section")
        elif not body:
            lines.append(f"'{name}' is empty")
        elif re.search(PLACEHOLDER_RX, body):
            lines.append(f"'{name}' still holds a placeholder: {re.search(PLACEHOLDER_RX, body).group(0)}")
        else:
            for rx, msg in checks.get(name, []):
                if not re.search(rx, body):
                    lines.append(f"'{name}': {msg}")
    return not lines, lines or [f"all {len(required)} sections filled"]


TEMPLATE_SECTIONS = ["Use case", "Trigger", "Tools and access", "Level", "Limits", "How it is checked"]


def judge_template(text):
    return _form(text, TEMPLATE_SECTIONS, {
        "Level": [(r"\bL[0-4]\b", "name the level, L0 to L4")],
        "Limits": [(r"(?i)usd|\$|budget", "give a spend limit per run"), (r"(?i)kill switch|stop", "say what stops it")],
        "Tools and access": [(r"(?i)read|write|none|no ", "say what it may read and what it may change")],
        "How it is checked": [(r"(?i)case|`[^`]+`|check", "name the cases or the check that judges it")],
    })


PLAN_SECTIONS = ["Starts at", "Week 1", "Week 2", "Week 3", "Week 4", "What would move it up", "What stops it"]


def judge_plan(text):
    return _form(text, PLAN_SECTIONS, {
        "Starts at": [(r"\bL[0-4]\b", "name the level it starts at, L0 to L4")],
        "What would move it up": [(r"\bL[1-4]\b", "name the next level"), (r"\d", "give the record it needs, with a number")],
    })


def check_contract(path):
    if not CONTRACT_PY.exists():
        return Result("contract", False, ["Module 17's contract tool (labs/m17/workspace/contract.py) is not in this "
                                          "labs checkout: pull the labs repository"])
    import importlib.util
    spec = importlib.util.spec_from_file_location("m17_contract", CONTRACT_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    errors = mod.validate_file(Path(path))
    if errors:
        return Result("contract", False, [str(e) for e in errors])
    data = tomllib.loads(Path(path).read_text())
    return Result("contract", True, [f"{data['agent']}: {data['level']}, owner {data['owner']}, next {data['next_level']['level']}"
                                     f" when the exam scores {data['next_level']['min_score']:g} with at most "
                                     f"{data['next_level']['max_critical_failures']} critical failure(s)"])


# --- the scorecard ----------------------------------------------------------------------------------------------------

def print_scorecard(results):
    for r in results:
        print(f"{'PASS    ' if r.ok else 'NOT yet '} {r.name}")
    print(f"m18 route 1: {sum(r.ok for r in results)} of {len(results)} layers pass")


def head(repo):
    p = run_cmd(["git", "-C", str(repo), "rev-parse", "HEAD"])
    return p.stdout.strip() if p.returncode == 0 else ""


def observe_from_record(repo):
    rec = Path(repo) / ".m18" / "observe.json"
    if not rec.exists():
        return Result("observe", False, ["not run yet: python3 -m checkers.m18.check observe --repo REPO"])
    d = json.loads(rec.read_text())
    where, ok = "", d["ok"]
    if d.get("commit"):
        if d["commit"] == head(repo):
            where = " on the current commit"
        else:
            n = run_cmd(["git", "-C", str(repo), "rev-list", "--count", f"{d['commit']}..HEAD"]).stdout.strip() or "?"
            where = (f" on {d['commit'][:7]}, {n} commit(s) since: rebuild and restart the stack, then run observe "
                     "again to judge the current code")
            ok = False
    return Result("observe", ok, [f"from the observe run at {d['time']}{where}"] + d["lines"])


def save_observe(repo, r):
    d = Path(repo) / ".m18"
    d.mkdir(exist_ok=True)
    (d / "observe.json").write_text(json.dumps({"ok": r.ok, "lines": r.lines, "commit": head(repo),
                                                "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, indent=2))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m checkers.m18.check", description="Module 18: the capstone")
    ap.add_argument("mode", choices=["chart", "observe", "pipeline", "gitops", "scorecard", "template", "plan", "contract"])
    ap.add_argument("--repo", default=os.path.expanduser(os.environ.get("M18_REPO", "~/m18/relay")))
    ap.add_argument("--file")
    ap.add_argument("--run", action="store_true", help="pipeline: run the jobs on this machine")
    ap.add_argument("--prometheus", default=f"http://127.0.0.1:{os.environ.get('PROMETHEUS_PORT', '9090')}")
    ap.add_argument("--api", default=f"http://127.0.0.1:{os.environ.get('RELAY_API_PORT', '3000')}")
    ap.add_argument("--receiver-host", default="host.docker.internal")
    ap.add_argument("--pack", default=os.path.expanduser(os.environ.get("M18_PACK", "~/m18/pack")),
                    help="observe: the pack whose burn_rules.py generated the rules (default ~/m18/pack)")
    a = ap.parse_args(argv)
    if a.mode in ("template", "plan", "contract"):
        if not a.file or not Path(a.file).exists():
            ap.error(f"{a.mode} needs --file with a file that exists")
        if a.mode == "contract":
            r = check_contract(a.file)
        else:
            ok, lines = (judge_template if a.mode == "template" else judge_plan)(Path(a.file).read_text())
            r = Result(a.mode, ok, lines)
        report(r)
        print(f"m18 {a.mode}: {'PASS' if r.ok else 'NOT yet'}")
        return 0 if r.ok else 1
    repo = Path(a.repo).expanduser()
    if not repo.is_dir():
        ap.error(f"no repository at {repo}")
    if a.mode == "scorecard":
        rs = [check_chart(repo), observe_from_record(repo), check_pipeline(repo), check_gitops(repo)]
        for r in rs:
            report(r)
        print()
        print_scorecard(rs)
        return 0 if all(r.ok for r in rs) else 1
    if a.mode == "chart":
        r = check_chart(repo)
    elif a.mode == "observe":
        r = check_observe(repo, a.prometheus.rstrip("/"), a.api.rstrip("/"), a.receiver_host, pack=a.pack)
        save_observe(repo, r)
    elif a.mode == "pipeline":
        r = check_pipeline(repo, do_run=a.run)
    else:
        r = check_gitops(repo)
    report(r)
    print(f"m18 {a.mode}: {'PASS' if r.ok else 'NOT yet'}")
    return 0 if r.ok else 1


if __name__ == "__main__":
    sys.exit(main())
