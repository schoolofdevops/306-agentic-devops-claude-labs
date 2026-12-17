"""Offline tests for the M6 checker. No cluster, no image builds, no network.

Commands are answered by a fake runner. The policy tests run the real pinned conftest (and helm) when they are
installed (checkers/m6/tools.sh) and are skipped otherwise.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from checkers.m6 import check

FIX = Path(__file__).parent / "fixtures"
GOOD = FIX / "repo-good"


class Proc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class FakeRunner:
    """Answers a command by the first rule whose words all appear in it, in order of the rules given."""

    def __init__(self, rules):
        self.rules = rules  # list of (tuple_of_words, Proc or callable(cmd, input) -> Proc)
        self.calls = []

    def __call__(self, cmd, input=None, timeout=None):
        self.calls.append(list(cmd))
        text = " ".join(cmd)
        for words, answer in self.rules:
            if all(w in text for w in words):
                return answer(cmd, input) if callable(answer) else answer
        return Proc(127, "", f"no fake for: {text}")


# --- Dockerfiles -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("user,ok", [
    ("10001", True), ("10001:10001", True), ("65532:65532", True),
    ("nonroot", False), ("nonroot:nonroot", False), ("root", False), ("0", False), ("0:0", False),
    ("", False), (None, False), ("10001:0", True),
])
def test_numeric_non_root(user, ok):
    assert check.is_numeric_non_root(user) is ok


def test_final_stage_user_reads_only_the_last_stage():
    text = "FROM golang AS b\nUSER 10001\nRUN go build\nFROM gcr.io/distroless/static\nCOPY --from=b /x /x\n"
    assert check.final_stage_user(text) is None
    text += "USER nonroot\n"
    assert check.final_stage_user(text) == "nonroot"
    assert check.final_stage_user("FROM a\nUSER 1:1\nuser 10001  # comment\n") == "10001"


def test_dockerfile_findings_flag_root_and_named_users(tmp_path):
    (tmp_path / "orders-api").mkdir()
    (tmp_path / "inventory-api").mkdir()
    (tmp_path / "orders-api" / "Dockerfile").write_text("FROM python:3.13-slim\nCMD [\"x\"]\n")
    (tmp_path / "inventory-api" / "Dockerfile").write_text("FROM scratch\nUSER nonroot\n")
    lines = check.dockerfile_user_findings(tmp_path)
    assert any("orders-api/Dockerfile" in l and "runs as root" in l for l in lines)
    assert any("inventory-api/Dockerfile" in l and "not a number" in l for l in lines)
    assert check.dockerfile_user_findings(GOOD) == []


def test_missing_dockerfile_is_a_finding(tmp_path):
    lines = check.dockerfile_user_findings(tmp_path)
    assert any("no Dockerfile" in l for l in lines)


# --- charts ------------------------------------------------------------------------------------------------------

def test_find_charts_by_chart_name():
    charts = check.find_charts(GOOD)
    assert set(charts) == {"orders-api", "inventory-api"}
    assert charts["orders-api"].name == "orders-api"


def test_find_charts_ignores_git_and_vendored(tmp_path):
    for p in (".git/x/orders-api", "node_modules/orders-api", "charts/orders-api"):
        d = tmp_path / p
        d.mkdir(parents=True)
        (d / "Chart.yaml").write_text("apiVersion: v2\nname: orders-api\nversion: 0.1.0\n")
    charts = check.find_charts(tmp_path)
    assert charts == {"orders-api": tmp_path / "charts" / "orders-api"}


def test_values_files():
    v = check.values_files(GOOD / "deploy" / "charts" / "orders-api")
    assert v["dev"].name == "values-dev.yaml" and v["prod"].name == "values-prod.yaml"


def test_parse_conftest_json():
    out = json.dumps([{"filename": "Combined", "namespace": "main", "successes": 3,
                       "failures": [{"msg": "a"}, {"msg": "b"}], "warnings": [{"msg": "w"}]}])
    fails, warns = check.parse_conftest(out)
    assert fails == ["a", "b"] and warns == ["w"]
    assert check.parse_conftest("[]") == ([], [])


def test_static_reports_missing_tools_by_name():
    run = FakeRunner([])
    res = check.check_static(GOOD, run=run, tools={"helm": None, "conftest": None, "kubeconform": None, "hadolint": None})
    assert not res.ok
    assert any("helm not found" in l for l in res.lines)
    assert any("checkers/m6/tools.sh" in l for l in res.lines)


def _static_fakes(conftest_out="[]", lint_rc=0, kubeconform_rc=0, hadolint_rc=0):
    rendered = (FIX / "good-prod.yaml").read_text()
    return FakeRunner([
        (("hadolint",), Proc(hadolint_rc, "" if hadolint_rc == 0 else "Dockerfile:3 DL3008 warning: Pin versions", "")),
        (("helm", "lint"), Proc(lint_rc, "1 chart(s) linted, 0 chart(s) failed" if lint_rc == 0 else "[ERROR] templates/", "")),
        (("helm", "template"), lambda cmd, inp: Proc(0, _as_release(rendered, cmd[2]), "")),
        (("kubeconform",), Proc(kubeconform_rc, "Summary: 3 resources found - Valid: 3, Invalid: 0, Errors: 0, Skipped: 0", "")),
        (("conftest",), lambda cmd, inp: Proc(0 if conftest_out == "[]" else 1, conftest_out, "")),
    ])


def _as_release(rendered, release):
    if release == "inventory-api":
        return rendered.replace("orders-api", "inventory-api").replace("8080", "8081")
    return rendered


TOOLS = {t: t for t in ("helm", "conftest", "kubeconform", "hadolint")}


def test_static_passes_when_every_tool_passes():
    run = _static_fakes()
    res = check.check_static(GOOD, run=run, tools=TOOLS)
    assert res.ok, res.lines
    # both charts linted with both values files, and rendered with prod values for the policy
    lints = [c for c in run.calls if c[:2] == ["helm", "lint"]]
    assert len(lints) == 4
    assert any("values-prod.yaml" in " ".join(c) for c in run.calls if c[:2] == ["helm", "template"])
    assert any(c[0] == "conftest" and "--combine" in c for c in run.calls)


def test_static_fails_on_policy_and_quotes_the_rule():
    out = json.dumps([{"filename": "Combined", "namespace": "main", "successes": 0,
                       "failures": [{"msg": "Deployment/orders-api: no PodDisruptionBudget selects its pods"}]}])
    res = check.check_static(GOOD, run=_static_fakes(conftest_out=out), tools=TOOLS)
    assert not res.ok
    assert any("no PodDisruptionBudget" in l for l in res.lines)


def test_static_fails_on_helm_lint_and_on_hadolint():
    assert not check.check_static(GOOD, run=_static_fakes(lint_rc=1), tools=TOOLS).ok
    res = check.check_static(GOOD, run=_static_fakes(hadolint_rc=1), tools=TOOLS)
    assert not res.ok and any("DL3008" in l for l in res.lines)


def test_static_fails_when_a_chart_is_missing(tmp_path):
    shutil.copytree(GOOD, tmp_path / "r")
    shutil.rmtree(tmp_path / "r" / "deploy" / "charts" / "inventory-api")
    res = check.check_static(tmp_path / "r", run=_static_fakes(), tools=TOOLS)
    assert not res.ok and any("no chart for inventory-api" in l for l in res.lines)


def test_static_fails_without_prod_values(tmp_path):
    shutil.copytree(GOOD, tmp_path / "r")
    (tmp_path / "r" / "deploy" / "charts" / "orders-api" / "values-prod.yaml").unlink()
    res = check.check_static(tmp_path / "r", run=_static_fakes(), tools=TOOLS)
    assert not res.ok and any("values-prod.yaml" in l for l in res.lines)


# --- the policy itself (real conftest, offline) ------------------------------------------------------------------

CONFTEST = check.find_tool("conftest")
needs_conftest = pytest.mark.skipif(CONFTEST is None, reason="conftest not installed (checkers/m6/tools.sh)")


def _policy(path):
    p = subprocess.run([CONFTEST, "test", "--combine", "--no-color", "-o", "json", "--policy", str(check.POLICY), str(path)],
                       capture_output=True, text=True)
    return check.parse_conftest(p.stdout)


@needs_conftest
def test_policy_passes_the_house_chart():
    fails, _ = _policy(FIX / "good-prod.yaml")
    assert fails == []


@needs_conftest
def test_policy_names_what_the_first_chart_lacks():
    fails, warns = _policy(FIX / "first-chart.yaml")
    text = "\n".join(fails)
    for words in ("no readinessProbe", "no PodDisruptionBudget", "1 replica", "no preStop", "resources.limits.memory",
                  "runAsNonRoot", "latest", "DATABASE_URL", "INVENTORY_API_KEY"):
        assert words in text, words
    assert any("/readyz for liveness" in w for w in warns)


@needs_conftest
def test_policy_rejects_a_budget_that_blocks_every_eviction(tmp_path):
    text = (FIX / "good-prod.yaml").read_text().replace("maxUnavailable: 1", "minAvailable: 2")
    (tmp_path / "x.yaml").write_text(text)
    fails, _ = _policy(tmp_path / "x.yaml")
    assert any("allows no eviction" in f for f in fails)


@needs_conftest
def test_policy_takes_the_autoscaler_floor_as_replicas(tmp_path):
    text = (FIX / "good-prod.yaml").read_text().replace("replicas: 2", "replicas: 1")
    hpa = ("---\napiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nmetadata:\n  name: orders-api\nspec:\n"
           "  minReplicas: 3\n  maxReplicas: 6\n  scaleTargetRef:\n    apiVersion: apps/v1\n    kind: Deployment\n"
           "    name: orders-api\n")
    (tmp_path / "x.yaml").write_text(text + hpa)
    fails, _ = _policy(tmp_path / "x.yaml")
    assert fails == []


@pytest.mark.skipif(CONFTEST is None or shutil.which("helm") is None, reason="needs conftest and helm")
def test_static_end_to_end_on_the_fixture_repo_without_kubeconform():
    tools = {"helm": shutil.which("helm"), "conftest": CONFTEST, "kubeconform": None, "hadolint": None}
    res = check.check_static(GOOD, run=check.run_cmd, tools=tools, require_all_tools=False)
    assert res.ok, res.lines


# --- images ------------------------------------------------------------------------------------------------------

def _inspect(user, size):
    return Proc(0, json.dumps([{"Config": {"User": user}, "Size": size}]), "")


def test_images_pass_small_numeric_non_root():
    run = FakeRunner([
        (("inspect", "northstar/orders-api:0.1.0"), _inspect("10001", 65_616_554)),
        (("inspect", "northstar/inventory-api:0.1.0"), _inspect("65532:65532", 3_130_193)),
    ])
    res = check.check_images({"orders-api": "northstar/orders-api:0.1.0", "inventory-api": "northstar/inventory-api:0.1.0"},
                             check.SIZE_LIMIT_MB, run=run)
    assert res.ok, res.lines
    assert any("65.6 MB" in l for l in res.lines)


def test_images_fail_named_user_root_and_size():
    run = FakeRunner([
        (("inspect", "o:1"), _inspect("", 400_000_000)),
        (("inspect", "i:1"), _inspect("nonroot", 3_000_000)),
    ])
    res = check.check_images({"orders-api": "o:1", "inventory-api": "i:1"}, check.SIZE_LIMIT_MB, run=run)
    assert not res.ok
    text = "\n".join(res.lines)
    assert "runs as root" in text and "not a number" in text and "over the" in text


def test_images_fail_when_not_built():
    run = FakeRunner([(("inspect",), Proc(1, "", "Error: No such image: o:1"))])
    res = check.check_images({"orders-api": "o:1"}, check.SIZE_LIMIT_MB, run=run)
    assert not res.ok and any("not built" in l for l in res.lines)


# --- live ---------------------------------------------------------------------------------------------------------

def test_parse_load_counts_per_target():
    log = "orders 200\norders 200\norders 000\ninventory 200\ninventory 503\nnoise\n"
    stats = check.parse_load(log)
    assert stats["orders"].total == 3 and stats["orders"].failed == 1
    assert stats["inventory"].failed == 1 and stats["inventory"].codes["503"] == 1


def _pods_json(names):
    return json.dumps({"items": [{"metadata": {"name": n}} for n in names]})


class Cluster:
    """A fake cluster for the live mode: deployments ready, pods listed, evictions answered in turn."""

    def __init__(self, load_log, evict_answers=None):
        self.load_log = load_log
        self.evict_answers = list(evict_answers or [])
        self.evicted = []

    def runner(self):
        def evict(cmd, inp):
            self.evicted.append(cmd[-3] if "--raw" in cmd else cmd)
            if self.evict_answers:
                return self.evict_answers.pop(0)
            return Proc(0, "{}", "")
        return FakeRunner([
            (("get", "deployment", "-o", "json"), Proc(0, json.dumps({"status": {"availableReplicas": 2}, "spec": {"replicas": 2}}), "")),
            (("get", "pods", "-l"), lambda c, i: Proc(0, _pods_json([c[c.index("-l") + 1].split("=")[1] + "-a",
                                                                     c[c.index("-l") + 1].split("=")[1] + "-b"]), "")),
            (("get", "deployment", "-o", "jsonpath"), Proc(0, "app.kubernetes.io/name=orders-api", "")),
            (("create", "--raw"), evict),
            (("run", "m6-load"), Proc(0, "pod/m6-load created", "")),
            (("wait",), Proc(0, "condition met", "")),
            (("rollout", "restart"), Proc(0, "restarted", "")),
            (("rollout", "status"), Proc(0, "successfully rolled out", "")),
            (("logs", "m6-load"), Proc(0, self.load_log, "")),
            (("delete", "pod", "m6-load"), Proc(0, "deleted", "")),
        ])


def test_live_passes_with_no_failed_requests():
    log = "".join(f"orders 200\ninventory 200\n" for _ in range(150))
    c = Cluster(log)
    res = check.check_live("northstar", "kind-m6", run=c.runner(), sleep=lambda s: None)
    assert res.ok, res.lines
    assert any("0 failed" in l for l in res.lines)


def test_live_fails_on_any_failed_request_and_shows_codes():
    log = "".join("orders 200\ninventory 200\n" for _ in range(150)) + "orders 000\norders 503\n"
    res = check.check_live("northstar", "kind-m6", run=Cluster(log).runner(), sleep=lambda s: None)
    assert not res.ok
    assert any("2 failed" in l and "000" in l for l in res.lines)


def test_live_needs_enough_requests_to_mean_anything():
    res = check.check_live("northstar", "kind-m6", run=Cluster("orders 200\ninventory 200\n").runner(), sleep=lambda s: None)
    assert not res.ok and any("too few requests" in l for l in res.lines)


def test_live_retries_an_eviction_the_budget_refuses():
    log = "".join("orders 200\ninventory 200\n" for _ in range(150))
    too_many = Proc(1, "", 'Error from server (TooManyRequests): Cannot evict pod as it would violate the pod\'s disruption budget.')
    c = Cluster(log, evict_answers=[Proc(0, "{}", ""), too_many, Proc(0, "{}", "")])
    res = check.check_live("northstar", "kind-m6", run=c.runner(), sleep=lambda s: None)
    assert res.ok, res.lines
    assert any("disruption budget" in l for l in res.lines)


def test_live_cleans_up_the_load_pod_even_when_a_step_fails():
    c = Cluster("")
    run = c.runner()
    run.rules.insert(0, (("rollout", "restart"), Proc(1, "", "deployments.apps \"orders-api\" not found")))
    res = check.check_live("northstar", "kind-m6", run=run, sleep=lambda s: None)
    assert not res.ok
    assert any(c_[:3] == ["kubectl", "--context", "kind-m6"] and "delete" in c_ and "m6-load" in c_ for c_ in run.calls)


def test_live_says_pending_without_a_cluster():
    run = FakeRunner([(("get", "deployment"), Proc(1, "", 'error: context "kind-m6" does not exist'))])
    res = check.check_live("northstar", "kind-m6", run=run, sleep=lambda s: None)
    assert not res.ok and any("no cluster" in l for l in res.lines)


def _live_log():
    return "".join("orders 200\ninventory 200\n" for _ in range(150))


def test_live_fails_when_the_pod_list_fails():
    run = Cluster(_live_log()).runner()
    run.rules.insert(0, (("get", "pods", "-l"), Proc(1, "", "error: the server is currently unable to handle the request")))
    res = check.check_live("northstar", "kind-m6", run=run, sleep=lambda s: None)
    assert not res.ok
    assert any("could not list" in l for l in res.lines), res.lines


def test_live_fails_when_a_deployment_has_no_pods_to_evict():
    run = Cluster(_live_log()).runner()
    run.rules.insert(0, (("get", "pods", "-l"), Proc(0, json.dumps({"items": []}), "")))
    res = check.check_live("northstar", "kind-m6", run=run, sleep=lambda s: None)
    assert not res.ok
    assert any("no pods to evict" in l for l in res.lines), res.lines


def test_live_counts_a_pod_already_gone_apart_from_an_eviction():
    gone = Proc(1, "", 'Error from server (NotFound): pods "orders-api-a" not found')
    c = Cluster(_live_log(), evict_answers=[gone])
    res = check.check_live("northstar", "kind-m6", run=c.runner(), sleep=lambda s: None)
    assert res.ok, res.lines  # the other pod of orders-api was evicted
    assert any("evicted 1 pod(s)" in l and "1 already gone" in l for l in res.lines), res.lines


def test_live_fails_when_no_pod_of_a_deployment_was_really_evicted():
    gone = Proc(1, "", 'Error from server (NotFound): pods "x" not found')
    c = Cluster(_live_log(), evict_answers=[gone, gone])
    res = check.check_live("northstar", "kind-m6", run=c.runner(), sleep=lambda s: None)
    assert not res.ok
    assert any("no pod was evicted" in l for l in res.lines), res.lines


def test_live_skips_pods_that_are_already_terminating():
    c = Cluster(_live_log())
    run = c.runner()
    items = {"items": [{"metadata": {"name": "old", "deletionTimestamp": "2026-12-17T00:00:00Z"}},
                       {"metadata": {"name": "new-a"}}, {"metadata": {"name": "new-b"}}]}
    run.rules.insert(0, (("get", "pods", "-l"), Proc(0, json.dumps(items), "")))
    res = check.check_live("northstar", "kind-m6", run=run, sleep=lambda s: None)
    assert res.ok, res.lines
    assert "old" not in " ".join(" ".join(x) for x in run.calls if "--raw" in x)


def test_live_fails_when_a_deployment_does_not_recover_after_the_drain():
    run = Cluster(_live_log()).runner()
    run.rules.insert(0, (("wait", "condition=Available"), Proc(1, "", "error: timed out waiting for the condition")))
    res = check.check_live("northstar", "kind-m6", run=run, sleep=lambda s: None)
    assert not res.ok
    assert any("not Available again" in l for l in res.lines), res.lines


def test_load_docs_without_pyyaml_says_how_to_install_it(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "yaml", None)
    with pytest.raises(SystemExit) as e:
        list(check.load_docs("a: 1"))
    assert "pip install" in str(e.value) and "pyyaml" in str(e.value).lower()


# --- service names ----------------------------------------------------------------------------------------------

def test_service_findings_want_a_service_named_after_the_service():
    docs = list(check.load_docs((FIX / "good-prod.yaml").read_text()))
    assert check.service_findings("orders-api", docs) == []
    renamed = (FIX / "good-prod.yaml").read_text().replace("name: orders-api\nspec:\n  selector", "name: orders-api-orders-api\nspec:\n  selector")
    found = check.service_findings("orders-api", list(check.load_docs(renamed)))
    assert any("no Service named orders-api" in f and "orders-api-orders-api" in f for f in found)
    wrong_port = (FIX / "good-prod.yaml").read_text().replace("    - port: 8080", "    - port: 80")
    assert any("port 8080" in f for f in check.service_findings("orders-api", list(check.load_docs(wrong_port))))


def test_static_fails_when_the_release_prefixes_the_service_name():
    rendered = (FIX / "good-prod.yaml").read_text().replace("name: orders-api\nspec:\n  selector", "name: orders-api-orders-api\nspec:\n  selector")
    run = _static_fakes()
    run.rules.insert(0, (("helm", "template", "orders-api"), Proc(0, rendered, "")))
    res = check.check_static(GOOD, run=run, tools=TOOLS)
    assert not res.ok and any("no Service named orders-api" in l for l in res.lines)


# --- your call ----------------------------------------------------------------------------------------------------

SPREAD = """      topologySpreadConstraints:
        - maxSkew: 1
          topologyKey: kubernetes.io/hostname
          whenUnsatisfiable: ScheduleAnyway
          labelSelector:
            matchLabels:
              app.kubernetes.io/name: orders-api
"""


def _with_spread(text, spread=SPREAD):
    return text.replace("      securityContext:\n        runAsNonRoot: true\n", spread + "      securityContext:\n        runAsNonRoot: true\n", 1)


def test_spread_findings():
    plain = (FIX / "good-prod.yaml").read_text()
    assert any("no topologySpreadConstraints" in f for f in check.spread_findings(list(check.load_docs(plain))))
    assert check.spread_findings(list(check.load_docs(_with_spread(plain)))) == []


def test_spread_must_select_the_deployments_own_pods():
    text = _with_spread((FIX / "good-prod.yaml").read_text(), SPREAD.replace("name: orders-api", "name: orders"))
    assert any("does not select its own pods" in f for f in check.spread_findings(list(check.load_docs(text))))


def test_spread_must_be_across_nodes():
    text = _with_spread((FIX / "good-prod.yaml").read_text(), SPREAD.replace("kubernetes.io/hostname", "topology.kubernetes.io/zone"))
    assert any("kubernetes.io/hostname" in f for f in check.spread_findings(list(check.load_docs(text))))


def test_yourcall_passes_when_both_charts_spread_their_pods():
    rendered = _with_spread((FIX / "good-prod.yaml").read_text())
    run = FakeRunner([(("helm", "template"), lambda cmd, inp: Proc(0, _as_release(rendered, cmd[2]), ""))])
    res = check.check_yourcall(GOOD, run=run, tools=TOOLS)
    assert res.ok, res.lines


def test_yourcall_says_what_the_spread_rule_guarantees():
    for mode, word in (("ScheduleAnyway", "preference"), ("DoNotSchedule", "guarantee")):
        rendered = _with_spread((FIX / "good-prod.yaml").read_text(), SPREAD.replace("ScheduleAnyway", mode))
        run = FakeRunner([(("helm", "template"), lambda cmd, inp, r=rendered: Proc(0, _as_release(r, cmd[2]), ""))])
        res = check.check_yourcall(GOOD, run=run, tools=TOOLS)
        assert res.ok, res.lines
        assert any(mode in l and word in l and "maxSkew 1" in l for l in res.lines), res.lines


def test_yourcall_fails_without_spread():
    rendered = (FIX / "good-prod.yaml").read_text()
    run = FakeRunner([(("helm", "template"), lambda cmd, inp: Proc(0, _as_release(rendered, cmd[2]), ""))])
    assert not check.check_yourcall(GOOD, run=run, tools=TOOLS).ok


# --- the command line ---------------------------------------------------------------------------------------------

def test_report_prints_pass_only_when_all_pass(capsys):
    code = check.report([check.Result("static", True, ["a"]), check.Result("images", False, ["b"])])
    out = capsys.readouterr().out
    assert code == 1 and "m6: NOT yet" in out and "images: NOT yet" in out
    code = check.report([check.Result("static", True, [])])
    assert code == 0 and "m6: PASS" in capsys.readouterr().out


@needs_conftest
def test_policy_accepts_a_url_whose_password_comes_from_a_secret_variable(tmp_path):
    text = (FIX / "good-prod.yaml").read_text().replace(
        "            - name: DATABASE_URL\n              valueFrom:\n                secretKeyRef:\n                  name: orders-api-db\n                  key: url\n",
        "            - name: DB_PASSWORD\n              valueFrom:\n                secretKeyRef:\n                  name: orders-api-db\n                  key: password\n"
        "            - name: DATABASE_URL\n              value: postgresql+asyncpg://orders:$(DB_PASSWORD)@postgres:5432/orders\n")
    assert "$(DB_PASSWORD)" in text
    (tmp_path / "x.yaml").write_text(text)
    fails, _ = _policy(tmp_path / "x.yaml")
    assert fails == []
