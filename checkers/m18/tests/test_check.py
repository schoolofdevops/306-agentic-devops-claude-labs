"""Offline tests for the M18 checker: no Docker, no cluster, no network, no model."""
import json
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml

from checkers.m18 import check as c

FIX = Path(__file__).parent / "fixtures"


def docs(text):
    return [d for d in yaml.safe_load_all(textwrap.dedent(text)) if d]


def ok(cmd, out="", rc=0, err=""):
    return subprocess.CompletedProcess(cmd, rc, out, err)


# --- which process a container runs ----------------------------------------------------------------------------

@pytest.mark.parametrize("cmd,want", [
    (["node", "dist/src/main-api.js"], "api"),
    (["node", "dist/src/main-worker.js"], "worker"),
    (["npm", "run", "start:worker"], "worker"),
    (["/nodejs/bin/node", "/app/dist/src/main-api.js"], "api"),
    (["sh", "-c", "echo hi"], None),
])
def test_process_of_a_command(cmd, want):
    assert c.process_of(cmd) == want


def test_effective_command_uses_the_image_when_the_chart_sets_none():
    container = {"image": "relay/worker:0.1.0"}
    image = {"Config": {"Entrypoint": ["/nodejs/bin/node"], "Cmd": ["dist/src/main-worker.js"]}}
    assert c.effective_command(container, image) == ["/nodejs/bin/node", "dist/src/main-worker.js"]
    container = {"image": "x", "args": ["dist/src/main-api.js"]}
    assert c.effective_command(container, image) == ["/nodejs/bin/node", "dist/src/main-api.js"]
    container = {"image": "x", "command": ["node"], "args": ["dist/src/main-api.js"]}
    assert c.effective_command(container, image) == ["node", "dist/src/main-api.js"]


# --- Services and the pods they send traffic to ----------------------------------------------------------------

RENDER = """
apiVersion: v1
kind: Service
metadata: {name: relay-api}
spec:
  selector: {app.kubernetes.io/name: relay, app.kubernetes.io/component: api}
  ports: [{port: 3000, targetPort: http}]
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: relay-api}
spec:
  replicas: 2
  template:
    metadata: {labels: {app.kubernetes.io/name: relay, app.kubernetes.io/component: api}}
    spec:
      containers:
        - name: api
          image: relay/relay:0.1.0
          args: [dist/src/main-api.js]
          ports: [{name: http, containerPort: 3000}]
          readinessProbe: {httpGet: {path: /readyz, port: http}}
          livenessProbe: {httpGet: {path: /healthz, port: http}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: relay-worker}
spec:
  replicas: 2
  template:
    metadata: {labels: {app.kubernetes.io/name: relay, app.kubernetes.io/component: worker}}
    spec:
      containers:
        - name: worker
          image: relay/relay:0.1.0
          args: [dist/src/main-worker.js]
          readinessProbe: {httpGet: {path: /readyz, port: 3000}}
"""


def test_served_is_true_only_for_pods_a_service_selects():
    d = docs(RENDER)
    svcs = [x for x in d if x["kind"] == "Service"]
    api, worker = [x for x in d if x["kind"] == "Deployment"]
    assert c.served(api, svcs)
    assert not c.served(worker, svcs)


def test_probe_port_resolves_names_and_numbers():
    d = docs(RENDER)
    api = d[1]["spec"]["template"]["spec"]["containers"][0]
    assert c.probe_target(api["readinessProbe"], api) == ("http", 3000, "/readyz")
    worker = d[2]["spec"]["template"]["spec"]["containers"][0]
    assert c.probe_target(worker["readinessProbe"], worker) == ("http", 3000, "/readyz")
    assert c.probe_target({"httpGet": {"path": "/x", "port": "metrics"}}, worker) == ("http", None, "/x")
    assert c.probe_target({"exec": {"command": ["node", "-e", "1"]}}, worker) == ("exec", ["node", "-e", "1"], None)
    assert c.probe_target({"tcpSocket": {"port": 6379}}, worker) == ("tcp", 6379, None)


def test_docker_run_args_follow_the_pod_spec():
    container = {"image": "relay/relay:0.1.0", "command": ["node"], "args": ["dist/src/main-worker.js"],
                 "env": [{"name": "MAX_ATTEMPTS", "value": "3"},
                         {"name": "REDIS_URL", "valueFrom": {"secretKeyRef": {"name": "relay-redis", "key": "url"}}},
                         {"name": "RELAY_SIGNING_SECRET", "valueFrom": {"secretKeyRef": {"name": "s", "key": "k"}}},
                         {"name": "FROM_MAP", "valueFrom": {"configMapKeyRef": {"name": "relay", "key": "a"}}}],
                 "envFrom": [{"configMapRef": {"name": "relay"}}],
                 "securityContext": {"runAsUser": 10001, "readOnlyRootFilesystem": True}}
    pod = {"securityContext": {"runAsNonRoot": True}}
    maps = {"relay": {"a": "1", "LOG": "info"}}
    args = c.docker_run_args(container, pod, maps, "m18-net", "m18-c-worker", "redis://m18-r:6379")
    s = " ".join(args)
    assert args[:2] == ["run", "-d"]
    assert "--network m18-net" in s and "--name m18-c-worker" in s
    assert "--entrypoint node" in s and s.endswith("relay/relay:0.1.0 dist/src/main-worker.js")
    assert "-e MAX_ATTEMPTS=3" in s and "-e FROM_MAP=1" in s and "-e LOG=info" in s
    assert "-e REDIS_URL=redis://m18-r:6379" in s
    assert "-e RELAY_SIGNING_SECRET=m18-check-placeholder" in s
    assert "--user 10001" in s and "--read-only" in s


# --- the chart layer, judged from probe results ------------------------------------------------------------------

def test_judge_probes_fails_a_probe_the_process_never_answers():
    results = [
        {"workload": "relay-api", "process": "api", "probe": "readinessProbe", "desc": "httpGet :3000/readyz", "ok": True},
        {"workload": "relay-api", "process": "api", "probe": "livenessProbe", "desc": "httpGet :3000/healthz", "ok": True,
         "without_redis": True},
        {"workload": "relay-worker", "process": "worker", "probe": "readinessProbe", "desc": "httpGet :3000/readyz",
         "ok": False, "detail": "connection refused (10 tries)"},
    ]
    good, lines = c.judge_probes(results, {"relay-api": "api", "relay-worker": "worker"}, running={"relay-api": True, "relay-worker": True})
    assert not good
    assert any("relay-worker" in l and "never" in l for l in lines)


def test_judge_probes_fails_a_liveness_probe_that_follows_redis():
    results = [
        {"workload": "relay-worker", "process": "worker", "probe": "livenessProbe", "desc": "exec node ping.js", "ok": True,
         "without_redis": False},
    ]
    good, lines = c.judge_probes(results, {"relay-api": "api", "relay-worker": "worker"}, running={"relay-api": True, "relay-worker": True})
    assert not good
    assert any("Redis" in l and "restart" in l for l in lines)


def test_judge_probes_needs_both_processes():
    good, lines = c.judge_probes([], {"relay-api": "api"}, running={"relay-api": True})
    assert not good
    assert any("worker" in l and "no Deployment" in l for l in lines)


def test_judge_probes_passes_and_says_what_it_ran():
    results = [
        {"workload": "relay-api", "process": "api", "probe": "readinessProbe", "desc": "httpGet :3000/readyz", "ok": True},
        {"workload": "relay-worker", "process": "worker", "probe": "livenessProbe", "desc": "exec test -f /tmp/alive",
         "ok": True, "without_redis": True},
    ]
    good, lines = c.judge_probes(results, {"relay-api": "api", "relay-worker": "worker"}, running={"relay-api": True, "relay-worker": True})
    assert good, lines
    assert any("relay-worker" in l and "exec" in l for l in lines)


def test_judge_probes_fails_a_process_that_exits():
    good, lines = c.judge_probes([], {"relay-api": "api", "relay-worker": "worker"},
                                 running={"relay-api": True, "relay-worker": False}, logs={"relay-worker": "Error: boom"})
    assert not good
    assert any("relay-worker" in l and "exited" in l and "boom" in l for l in lines)


# --- the house policy for a queue worker (conftest, when it is installed) --------------------------------------

def conftest_or_skip():
    tool = c.find_tool("conftest")
    if not tool:
        pytest.skip("conftest not installed (checkers/m6/tools.sh)")
    return tool


def policy_failures(tmp_path, text):
    tool = conftest_or_skip()
    f = tmp_path / "render.yaml"
    f.write_text(textwrap.dedent(text))
    p = subprocess.run([tool, "test", "--combine", "--no-color", "-o", "json", "--policy", str(c.POLICY), str(f)],
                       capture_output=True, text=True)
    fails, _ = c.parse_conftest(p.stdout)
    return fails


GOOD = (FIX / "render-good.yaml").read_text() if (FIX / "render-good.yaml").exists() else ""


def test_policy_passes_the_good_render(tmp_path):
    assert policy_failures(tmp_path, GOOD) == []


def test_policy_does_not_ask_a_worker_no_service_selects_for_a_readiness_probe_or_a_prestop(tmp_path):
    fails = policy_failures(tmp_path, GOOD)
    assert not any("relay-worker" in f and ("readinessProbe" in f or "preStop" in f) for f in fails)


def test_policy_still_asks_a_served_deployment_for_readiness_and_prestop(tmp_path):
    bad = GOOD.replace("readinessProbe:", "notReadiness:").replace("preStop:", "notPreStop:")
    fails = policy_failures(tmp_path, bad)
    assert any("relay-api" in f and "readinessProbe" in f for f in fails)
    assert any("relay-api" in f and "preStop" in f for f in fails)


def test_policy_keeps_the_other_house_rules_for_the_worker(tmp_path):
    bad = GOOD.replace("runAsNonRoot: true", "runAsNonRoot: false").replace("replicas: 2", "replicas: 1")
    fails = policy_failures(tmp_path, bad)
    assert any("relay-worker" in f and "runAsNonRoot" in f for f in fails)
    assert any("relay-worker" in f and "replica" in f for f in fails)


def test_policy_refuses_a_service_that_selects_the_worker(tmp_path):
    bad = GOOD + textwrap.dedent("""
    ---
    apiVersion: v1
    kind: Service
    metadata: {name: relay-worker}
    spec:
      selector: {app.kubernetes.io/name: relay, app.kubernetes.io/component: worker}
      ports: [{port: 3000, targetPort: 3000}]
    """)
    fails = policy_failures(tmp_path, bad)
    assert any("relay-worker" in f and "no port" in f for f in fails)


# --- Dockerfiles --------------------------------------------------------------------------------------------------

def test_dockerfiles_found_outside_node_modules(tmp_path):
    (tmp_path / "Dockerfile").write_text("FROM node:22\nUSER 10001\n")
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "Dockerfile.worker").write_text("FROM node:22\nUSER node\n")
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / "node_modules" / "x" / "Dockerfile").write_text("FROM scratch\n")
    found = c.find_dockerfiles(tmp_path)
    assert [p.relative_to(tmp_path).as_posix() for p in found] == ["Dockerfile", "docker/Dockerfile.worker"]
    lines = c.dockerfile_user_findings(found, tmp_path)
    assert lines == ["docker/Dockerfile.worker: USER node is not a number; Kubernetes cannot verify runAsNonRoot "
                     "against a name (use the numeric id, for example 10001 or 65532:65532)"]


def test_no_dockerfile_is_a_finding(tmp_path):
    assert c.dockerfile_user_findings([], tmp_path) == ["no Dockerfile in the repository"]


# --- the observability layer --------------------------------------------------------------------------------------

SLO = """
period_days = 30
time_scale = 12
scrape_interval_seconds = 5

[[slo]]
name = "{name}"
service = "{service}"
user_action = "a partner receives the webhook"
code_path = "src/worker.ts:runOnce"
objective = 0.99
total = '{total}'
errors = '{errors}'
why = "x"
"""


def test_objective_metrics_are_read_from_the_selectors():
    spec = {"slo": [{"name": "a", "service": "relay-worker", "total": 'relay_deliveries_total{job="relay-worker"}',
                     "errors": 'relay_deliveries_total{job="relay-worker",outcome!="delivered"}'}]}
    assert c.objective_metrics(spec) == {"a": {"relay_deliveries_total"}}


def test_judge_observe_needs_errors_from_failed_deliveries_and_a_backlog_gauge():
    phases = {
        "scraped": {"relay-api": 1, "relay-worker": 1},
        "rules_loaded": ["DeliveryFastBurn"], "rules_expected": ["DeliveryFastBurn"],
        "objectives": {"enqueue": {"good_total": 20, "fail_errors": 0}},
        "receiver": {"good": 20, "failed": 30},
        "backlog": {},
    }
    good, lines = c.judge_observe(phases)
    assert not good
    assert any("enqueue" in l and "no error" in l for l in lines)
    assert any("backlog" in l.lower() and "no gauge" in l for l in lines)


def test_judge_observe_passes_on_a_queue_shaped_setup():
    phases = {
        "scraped": {"relay-api": 1, "relay-worker": 1},
        "rules_loaded": ["DeliveryFastBurn", "DeliverySlowBurn"], "rules_expected": ["DeliveryFastBurn", "DeliverySlowBurn"],
        "objectives": {"delivery": {"good_total": 20, "fail_errors": 12}},
        "receiver": {"good": 20, "failed": 30},
        "backlog": {"relay_queue_depth{queue=\"pending\"}": 19},
    }
    good, lines = c.judge_observe(phases)
    assert good, lines


def test_judge_observe_needs_two_processes_scraped_and_the_rules_loaded():
    phases = {
        "scraped": {"relay-api": 1, "relay-worker": 0},
        "rules_loaded": [], "rules_expected": ["DeliveryFastBurn"],
        "objectives": {"delivery": {"good_total": 20, "fail_errors": 12}},
        "receiver": {"good": 20, "failed": 30},
        "backlog": {"relay_queue_depth": 19},
    }
    good, lines = c.judge_observe(phases)
    assert not good
    assert any("relay-worker" in l and "down" in l for l in lines)
    assert any("DeliveryFastBurn" in l and "not loaded" in l for l in lines)


def test_gauges_that_rose_uses_metadata_and_the_before_and_after():
    meta = {"relay_queue_depth": [{"type": "gauge"}], "relay_deliveries_total": [{"type": "counter"}],
            "process_resident_memory_bytes": [{"type": "gauge"}]}
    before = {('relay_queue_depth', 'queue="pending"'): 0, ('process_resident_memory_bytes', ''): 5e7}
    after = {('relay_queue_depth', 'queue="pending"'): 18, ('process_resident_memory_bytes', ''): 5.1e7}
    assert c.gauges_that_rose(meta, before, after, at_least=10) == {'relay_queue_depth{queue="pending"}': 18}


# --- the pipeline layer --------------------------------------------------------------------------------------------

def write_workflow(tmp_path, text):
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True, exist_ok=True)
    (wf / "ci.yml").write_text(textwrap.dedent(text))
    return tmp_path


PIPE = (FIX / "ci-good.yml").read_text() if (FIX / "ci-good.yml").exists() else ""


def test_pipeline_static_passes_a_node_pipeline(tmp_path):
    good, lines = c.check_pipeline_static(write_workflow(tmp_path, PIPE), languages={"typescript"})
    assert good, lines


def test_pipeline_static_refuses_sast_rules_for_other_languages(tmp_path):
    bad = PIPE.replace("--config p/typescript --config p/javascript", "--config p/python --config p/golang")
    good, lines = c.check_pipeline_static(write_workflow(tmp_path, bad), languages={"typescript"})
    assert not good
    assert any("SAST" in l and "typescript" in l.lower() for l in lines)


def test_pipeline_static_refuses_a_weakened_scanner(tmp_path):
    bad = PIPE.replace("--exit-code 1", "--exit-code 0", 1)
    good, lines = c.check_pipeline_static(write_workflow(tmp_path, bad), languages={"typescript"})
    assert not good
    assert any("exit-code 0" in l for l in lines)
    bad = PIPE.replace("    name: secret scan\n", "    name: secret scan\n    continue-on-error: true\n")
    good, lines = c.check_pipeline_static(write_workflow(tmp_path, bad), languages={"typescript"})
    assert not good and any("continue-on-error" in l for l in lines)


def test_pipeline_static_needs_unit_tests_that_run_the_apps_own_tests(tmp_path):
    bad = PIPE.replace("npm test", "python -m pytest -q")
    good, lines = c.check_pipeline_static(write_workflow(tmp_path, bad), languages={"typescript"})
    assert not good
    assert any("unit" in l and "npm test" in l for l in lines)


def test_pipeline_static_needs_a_gate_over_every_stage(tmp_path):
    bad = PIPE.replace("needs: [images, unit, integration, sca, sast, secrets, image-scan]", "needs: [images, unit]")
    good, lines = c.check_pipeline_static(write_workflow(tmp_path, bad), languages={"typescript"})
    assert not good
    assert any("gate" in l and "sast" in l for l in lines)


def test_pipeline_static_with_no_workflow(tmp_path):
    good, lines = c.check_pipeline_static(tmp_path, languages={"typescript"})
    assert not good and lines == ["no workflow in .github/workflows/"]


def test_judge_canaries_needs_red_on_the_canary_and_green_as_it_is():
    runs = {
        "clean": {"sca": 0, "sast": 0, "secrets": 0, "unit": 0, "build": 0},
        "canary": {"sca": 1, "sast": 0, "secrets": 1},
        "found": {"sca": True, "sast": False, "secrets": True},
    }
    good, lines = c.judge_canaries(runs)
    assert not good
    assert any(l.startswith("sast") and "stayed green" in l for l in lines)


def test_judge_canaries_red_on_a_crash_is_not_a_finding():
    runs = {
        "clean": {"sca": 0, "sast": 0, "secrets": 0, "unit": 0, "build": 0},
        "canary": {"sca": 1, "sast": 1, "secrets": 1},
        "found": {"sca": True, "sast": False, "secrets": True},
    }
    good, lines = c.judge_canaries(runs)
    assert not good
    assert any(l.startswith("sast") and "not on the canary" in l for l in lines)


def test_judge_canaries_passes():
    runs = {
        "clean": {"sca": 0, "sast": 0, "secrets": 0, "unit": 0, "build": 0},
        "canary": {"sca": 1, "sast": 1, "secrets": 1},
        "found": {"sca": True, "sast": True, "secrets": True},
    }
    good, lines = c.judge_canaries(runs)
    assert good, lines


def test_expressions_are_filled_for_a_local_run():
    env = {"TRIVY_IMAGE": "aquasec/trivy:0.63.0"}
    assert c.fill("docker run ${{ env.TRIVY_IMAGE }} fs .", env, "/w") == "docker run aquasec/trivy:0.63.0 fs ."
    assert c.fill("cd ${{ github.workspace }}", env, "/w") == "cd /w"
    with pytest.raises(c.CannotRunLocally):
        c.fill("echo ${{ secrets.TOKEN }}", env, "/w")


# --- the GitOps layer -----------------------------------------------------------------------------------------------

ROLLOUT = """
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata: {name: relay-worker}
spec:
  replicas: 4
  strategy:
    canary:
      steps:
        - setWeight: 25
        - pause: {duration: 30s}
        - analysis: {templates: [{templateName: relay-worker-canary}]}
        - setWeight: 100
---
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata: {name: relay-worker-canary}
spec:
  metrics:
    - name: canary-traffic
      successCondition: len(result) > 0 && result[0] >= 1
      provider: {prometheus: {query: 'sum(rate(relay_deliveries_total{rollouts_pod_template_hash="{{args.canary-hash}}"}[1m]))'}}
    - name: canary-error-ratio
      successCondition: len(result) > 0 && result[0] < 0.144
      provider: {prometheus: {query: 'sum(rate(relay_deliveries_total{outcome!="delivered",rollouts_pod_template_hash="{{args.canary-hash}}"}[1m])) / sum(rate(relay_deliveries_total{rollouts_pod_template_hash="{{args.canary-hash}}"}[1m]))'}}
"""


def test_judge_canary_analysis_works_for_a_queue_metric():
    d = docs(ROLLOUT)
    good, lines = c.judge_gitops(d, [("abc1234", "worker canary", "Blast radius: x\nRoll back: y")])
    assert good, lines


def test_judge_canary_analysis_refuses_no_data_passing():
    d = docs(ROLLOUT.replace("len(result) > 0 && result[0] < 0.144", "isNaN(result[0]) || result[0] < 0.144"))
    good, lines = c.judge_gitops(d, [("abc1234", "x", "Blast radius: x\nRoll back: y")])
    assert not good and any("no data" in l for l in lines)


def test_judge_gitops_needs_a_rollout_and_a_note():
    d = [x for x in docs(ROLLOUT) if x["kind"] != "Rollout"]
    good, lines = c.judge_gitops(d, [("abc1234", "x", "no note")])
    assert not good
    assert any("Rollout" in l for l in lines)
    assert any("Blast radius" in l for l in lines)


# --- route 2 and the endings ---------------------------------------------------------------------------------------

def test_template_form_passes_the_worked_example():
    good, lines = c.judge_template((FIX / "agent-good.md").read_text())
    assert good, lines


def test_template_form_names_what_is_missing():
    text = (FIX / "agent-good.md").read_text()
    text = text.replace("L1 Investigate", "<the level>")
    text = text.split("## How it is checked")[0]
    good, lines = c.judge_template(text)
    assert not good
    assert any("How it is checked" in l for l in lines)
    assert any("Level" in l for l in lines)


def test_plan_form():
    good, lines = c.judge_plan((FIX / "plan-good.md").read_text())
    assert good, lines
    good, lines = c.judge_plan("# 30-day plan\n\n## Week 1\n\nread\n")
    assert not good
    assert any("Starts at" in l for l in lines)


def test_scorecard_prints_one_line_per_layer(capsys):
    results = [c.Result("chart", True, ["a"]), c.Result("observe", False, ["b"]),
               c.Result("pipeline", False, ["c"]), c.Result("gitops", True, ["d"])]
    c.print_scorecard(results)
    out = capsys.readouterr().out.splitlines()
    assert out[:4] == ["PASS     chart", "NOT yet  observe", "NOT yet  pipeline", "PASS     gitops"]
    assert out[-1] == "m18 route 1: 2 of 4 layers pass"


def test_a_statefulset_worker_is_held_to_the_house_rules(tmp_path):
    sts = GOOD.replace("kind: Deployment\nmetadata: {name: relay-worker}", "kind: StatefulSet\nmetadata: {name: relay-worker}")
    assert "kind: StatefulSet" in sts
    assert policy_failures(tmp_path, sts) == []
    bad = sts.replace("runAsNonRoot: true, runAsUser: 10001}\n      terminationGracePeriodSeconds: 30",
                      "runAsNonRoot: false, runAsUser: 10001}\n      terminationGracePeriodSeconds: 30")
    fails = policy_failures(tmp_path, bad)
    assert any("StatefulSet/relay-worker" in f and "runAsNonRoot" in f for f in fails)


def test_workloads_include_statefulsets():
    d = docs("kind: StatefulSet\nmetadata: {name: w}\n---\nkind: Deployment\nmetadata: {name: a}\n---\nkind: Job\nmetadata: {name: j}\n")
    assert [x["metadata"]["name"] for x in c.workloads(d)] == ["w", "a"]


def test_a_process_that_exits_without_redis_is_reported_not_blamed_on_the_probe():
    results = [{"workload": "relay-worker", "process": "worker", "probe": "livenessProbe", "desc": "httpGet :3001/healthz",
                "ok": True, "without_redis": False, "exited_without_redis": "SocketClosedUnexpectedlyError: Socket closed"}]
    good, lines = c.judge_probes(results, {"relay-api": "api", "relay-worker": "worker"}, running={"relay-api": True, "relay-worker": True})
    assert good, lines
    assert any("relay-worker" in l and "exits" in l and "SocketClosed" in l for l in lines)


def test_the_blank_templates_do_not_pass():
    labs = Path(__file__).resolve().parents[3] / "labs" / "m18" / "templates"
    good, lines = c.judge_template((labs / "agent.md").read_text())
    assert not good and any("placeholder" in l for l in lines)
    good, lines = c.judge_plan((labs / "plan-30-days.md").read_text())
    assert not good and any("placeholder" in l for l in lines)
    good, lines = c.judge_template((labs / "example-agent.md").read_text())
    assert good, lines


def test_burn_rules_comes_from_the_learners_pack_when_there_is_one(tmp_path):
    pack = tmp_path / "pack"
    script = pack / "observability-setup" / "scripts" / "burn_rules.py"
    script.parent.mkdir(parents=True)
    script.write_text("# a pack's own copy\n")
    assert c.burn_rules_script(pack) == script
    assert c.burn_rules_script(tmp_path / "no-pack") == c.BURN_RULES


def test_the_canaries_look_like_what_the_scanners_catch(tmp_path):
    (tmp_path / "package-lock.json").write_text(json.dumps({"packages": {"": {"name": "relay"}}}))
    c.plant_canaries(tmp_path)
    settings = (tmp_path / "src" / "m18-canary-settings.ts").read_text()
    import re
    assert re.search("AK" + r"IA[A-Z2-7]{16}\b", settings), settings  # gitleaks' aws-access-token alphabet
    lock = json.loads((tmp_path / "package-lock.json").read_text())
    assert lock["packages"]["node_modules/lodash"]["version"] == "4.17.15"


def test_scratch_copies_live_inside_the_repository_folder(tmp_path):
    # Docker Desktop and Colima share the home folder with containers, not the system temp folder
    assert c.scratch_parent(tmp_path) == tmp_path / ".m18"


@pytest.mark.parametrize("cond,failed,want", [
    (None, False, True),
    ("always()", True, True),
    ("failure()", False, False),
    ("failure()", True, True),
    ("success()", True, False),
    ("always() && (github.event_name == 'schedule' || github.event_name == 'workflow_dispatch')", False, False),
    ("github.event_name != 'pull_request'", False, True),
    ("${{ github.event_name == 'push' }}", False, True),
])
def test_step_conditions_are_judged_as_a_push(cond, failed, want):
    assert c.step_runs(cond, failed) is want


def test_an_expression_in_env_is_filled_for_a_push():
    assert c.fill("${{ github.event_name != 'pull_request' }}", {}, "/w") == "true"


def test_service_ports_move_to_free_local_ports():
    services = {"redis": {"image": "redis:7.4.1-alpine", "ports": ["6379:6379"]}}
    plan = c.service_plan(services, free_port=lambda: 41234)
    assert plan == [{"name": "redis", "image": "redis:7.4.1-alpine", "maps": {6379: (41234, 6379)}}]
    text = "REDIS_URL=redis://127.0.0.1:6379 and localhost:6379 but not :63790"
    assert c.move_ports(text, plan) == "REDIS_URL=redis://127.0.0.1:41234 and localhost:41234 but not :63790"


def test_setup_python_becomes_a_venv_in_the_copy(tmp_path):
    job = {"steps": [{"uses": "actions/checkout@v4"}, {"uses": "actions/setup-python@v5"}, {"run": "pip install x"}]}
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, 0, "ok\n", "")
    import io
    rc, out, skipped = c.run_job(job, {}, tmp_path, run, io.StringIO())
    assert rc == 0
    assert calls[0][0][:3] == [c.sys.executable, "-m", "venv"] and str(tmp_path) in calls[0][0][3]
    env = calls[1][1]["env"]
    assert env["PATH"].startswith(str(tmp_path / ".ci-venv" / "bin"))
    assert "actions/setup-python@v5 (a venv in the scratch copy)" in skipped


def test_a_job_copy_is_the_committed_tree_not_the_working_folder(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.txt").write_text("committed\n")
    (repo / ".gitignore").write_text(".secrets/\n")
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    g("init", "-q")
    g("add", "-A")
    g("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "c")
    (repo / ".secrets").mkdir()
    (repo / ".secrets" / "token").write_text("glsa_x\n")
    (repo / "untracked.txt").write_text("x\n")
    dest = tmp_path / "copy"
    c.checkout_copy(repo, dest)
    assert (dest / "a.txt").exists()
    assert not (dest / ".secrets").exists()
    assert not (dest / "untracked.txt").exists()


def test_the_observe_record_says_which_commit_it_judged(tmp_path):
    repo = tmp_path / "relay"
    repo.mkdir()
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True)
    g("init", "-q")
    (repo / "a").write_text("1")
    g("add", "-A")
    g("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "one")
    c.save_observe(repo, c.Result("observe", True, ["ok"]))
    assert "on the current commit" in c.observe_from_record(repo).lines[0]
    (repo / "a").write_text("2")
    g("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qam", "two")
    r = c.observe_from_record(repo)
    assert not r.ok, "a pass on an older commit does not judge the current code"
    assert "1 commit(s) since" in r.lines[0]


def test_a_pipeline_record_from_another_commit_is_stale(tmp_path):
    repo = tmp_path / "relay"
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "ci.yml").write_text(PIPE)
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True)
    g("init", "-q")
    g("add", "-A")
    g("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "one")
    (repo / ".m18").mkdir()
    rec = {"workflow": c.workflow_hash(repo), "commit": c.head(repo), "time": "t",
           "clean": {"build": 0, "unit": 0, "sca": 0, "sast": 0, "secrets": 0, "image": 0},
           "canary": {"sca": 1, "sast": 1, "secrets": 1}, "found": {"sca": True, "sast": True, "secrets": True},
           "skipped": [], "not_run": []}
    (repo / ".m18" / "pipeline.json").write_text(json.dumps(rec))
    assert c.check_pipeline(repo).ok
    (repo / "a").write_text("2")
    g("add", "-A")
    g("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "two")
    r = c.check_pipeline(repo)
    assert not r.ok and any("run with --run" in l and "commit" in l for l in r.lines)
