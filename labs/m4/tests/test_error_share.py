"""Offline tests for skills/on-call-triage/scripts/error_share.py (run: python -m pytest labs/m4/tests)."""
import importlib.util
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "skills" / "on-call-triage" / "scripts" / "error_share.py"


def load():
    spec = importlib.util.spec_from_file_location("error_share", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


T0 = """# HELP orders_api_requests_total Total HTTP requests
# TYPE orders_api_requests_total counter
orders_api_requests_total{method="GET",path="/healthz",status="200"} 50.0
orders_api_requests_total{method="GET",path="/api/v1/products",status="200"} 900.0
orders_api_requests_total{method="GET",path="/api/v1/products",status="503"} 10.0
orders_api_upstream_retries_total 4.0
"""
T1 = """orders_api_requests_total{method="GET",path="/healthz",status="200"} 80.0
orders_api_requests_total{method="GET",path="/api/v1/products",status="200"} 960.0
orders_api_requests_total{method="GET",path="/api/v1/products",status="503"} 50.0
orders_api_requests_total{method="GET",path="/api/v1/orders",status="500"} 20.0
orders_api_upstream_retries_total 64.0
"""


def write(tmp, name, t0, t1, seconds=30):
    (tmp / f"{name}.t0.prom").write_text(t0)
    (tmp / f"{name}.t1.prom").write_text(t1)
    (tmp / "window.json").write_text(json.dumps({"t0": "a", "t1": "b", "seconds": seconds}))


def test_window_share_uses_deltas_and_skips_probes(tmp_path):
    write(tmp_path, "orders-api", T0, T1)
    r = load().analyse_service(tmp_path, "orders-api")
    # window: 60 ok + 40 x 503 + 20 x 500 = 120 requests, 60 errors; /healthz is left out
    assert r["requests"] == 120
    assert r["errors_5xx"] == 60
    assert r["error_share_pct"] == 50.0
    assert r["requests_per_second"] == 4.0
    assert r["upstream_retries"] == 60


def test_series_new_in_t1_counts_from_zero(tmp_path):
    write(tmp_path, "orders-api", T0, T1)
    r = load().analyse_service(tmp_path, "orders-api")
    paths = {(p["path"], p["status"]): p["count"] for p in r["by_path"]}
    assert paths[("/api/v1/orders", "500")] == 20


def test_counter_reset_fails_closed(tmp_path):
    write(tmp_path, "orders-api", T1, T0)
    r = load().analyse_service(tmp_path, "orders-api")
    assert r["status"] == "unusable"
    assert "went down" in r["reason"]


def test_no_traffic_is_not_zero_errors(tmp_path):
    write(tmp_path, "orders-api", T0, T0)
    r = load().analyse_service(tmp_path, "orders-api")
    assert r["status"] == "unusable"
    assert r["error_share_pct"] is None


def test_missing_scrape_is_unusable(tmp_path):
    (tmp_path / "window.json").write_text(json.dumps({"seconds": 30}))
    (tmp_path / "orders-api.t0.prom").write_text("")
    r = load().analyse_service(tmp_path, "orders-api")
    assert r["status"] == "unusable"


def test_cli_json_and_exit_code(tmp_path):
    write(tmp_path, "orders-api", T0, T1)
    out = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path), "--json"], capture_output=True, text=True)
    assert out.returncode == 1  # inventory-api has no scrapes: unusable
    data = json.loads(out.stdout)
    assert data["services"]["orders-api"]["error_share_pct"] == 50.0
    assert data["services"]["inventory-api"]["status"] == "unusable"
