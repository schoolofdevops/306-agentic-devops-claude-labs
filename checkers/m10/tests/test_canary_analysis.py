"""Tests for skills/gitops-and-canary/scripts/canary_analysis.py: the canary's pass mark is generated from the
objective in observability/slo.toml, never typed, so the script is what gets tested."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "skills" / "gitops-and-canary" / "scripts" / "canary_analysis.py"
spec = importlib.util.spec_from_file_location("canary_analysis", SCRIPT)
ca = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ca)

SLO = """
period_days = 30
time_scale = 12
scrape_interval_seconds = 5

[[slo]]
name = "stock-read"
service = "inventory-api"
user_action = "a customer sees whether a product is in stock"
code_path = "inventory-api/internal/handler/handler.go:New"
objective = 0.99
total = 'http_requests_total{job="inventory-api",method="GET",route="/api/v1/products/{id}"}'
errors = 'http_requests_total{job="inventory-api",method="GET",route="/api/v1/products/{id}",status=~"5.."}'
why = "every order starts here"
"""


@pytest.fixture
def slo_file(tmp_path):
    p = tmp_path / "slo.toml"
    p.write_text(SLO)
    return p


def plan(slo_file, **kw):
    return ca.build(ca.load_slo(slo_file, "stock-read"), **kw)


def test_error_threshold_is_the_fast_burn_line_of_the_objective(slo_file):
    p = plan(slo_file)
    assert p["max_error_ratio"] == pytest.approx(0.144)  # 14.4 x (1 - 0.99)


def test_queries_select_only_the_canary_pods(slo_file):
    text = ca.render(plan(slo_file))
    assert 'rollouts_pod_template_hash="{{args.canary-hash}}"' in text
    # every selector in every query carries the canary hash
    for line in text.splitlines():
        if "http_requests_total{" in line:
            assert line.count("http_requests_total{") == line.count("rollouts_pod_template_hash=")


def test_there_is_a_traffic_check_and_an_error_check(slo_file):
    text = ca.render(plan(slo_file))
    assert "name: canary-traffic" in text and "name: canary-error-ratio" in text
    assert "successCondition: len(result) > 0 && result[0] >= 1" in text
    assert "successCondition: len(result) > 0 && result[0] < 0.144" in text


def test_no_data_never_passes(slo_file):
    text = ca.render(plan(slo_file))
    assert "isNaN" not in text and "len(result) == 0" not in text and "or vector(0)" not in text


def test_minimum_traffic_is_a_choice_and_must_be_positive(slo_file):
    assert "result[0] >= 2" in ca.render(plan(slo_file, min_rps=2))
    with pytest.raises(ValueError):
        plan(slo_file, min_rps=0)


def test_unknown_objective_is_refused(slo_file):
    with pytest.raises(KeyError):
        ca.load_slo(slo_file, "place-orders")


def test_template_name_and_counts(slo_file):
    text = ca.render(plan(slo_file))
    assert "kind: AnalysisTemplate" in text and "name: inventory-api-canary" in text
    assert text.count("failureLimit: 1") == 2 and text.count("count: 4") == 2


def test_cli_writes_the_file(slo_file, tmp_path):
    out = tmp_path / "canary.yaml"
    r = subprocess.run([sys.executable, str(SCRIPT), "--slo", str(slo_file), "--name", "stock-read", "--out", str(out)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "kind: AnalysisTemplate" in out.read_text()
    assert "0.144" in r.stdout


def test_output_is_valid_yaml_when_pyyaml_is_there(slo_file):
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load(ca.render(plan(slo_file)))
    names = [m["name"] for m in doc["spec"]["metrics"]]
    assert names == ["canary-traffic", "canary-error-ratio"]


def test_a_stricter_burn_factor_lowers_the_line(slo_file):
    p = plan(slo_file, burn_factor=6)
    assert p["max_error_ratio"] == pytest.approx(0.06)
    assert "result[0] < 0.06" in ca.render(p) and "6 x (1 - 0.99)" in ca.render(p)


def test_burn_factor_must_be_positive(slo_file):
    with pytest.raises(ValueError):
        plan(slo_file, burn_factor=0)


def test_cli_takes_the_burn_factor(slo_file, tmp_path):
    out = tmp_path / "c.yaml"
    r = subprocess.run([sys.executable, str(SCRIPT), "--slo", str(slo_file), "--name", "stock-read", "--burn-factor", "6",
                        "--out", str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "result[0] < 0.06" in out.read_text()
