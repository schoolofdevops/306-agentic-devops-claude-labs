from unittest.mock import patch, AsyncMock
from fastapi.testclient import TestClient
from src.main import create_app


def test_healthz():
    app = create_app()
    client = TestClient(app)
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_info():
    app = create_app()
    client = TestClient(app)
    resp = client.get("/api/v1/info")
    assert resp.status_code == 200
    data = resp.json()
    assert "hostname" in data
    assert "version" in data
    assert data["service"] == "orders-api"


def test_metrics_endpoint():
    app = create_app()
    client = TestClient(app)
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "orders_api_requests_total" in resp.text


def test_dashboard_serves():
    app = create_app()
    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Northstar Commerce" in resp.text


class _Resp:
    def __init__(self, status_code):
        self.status_code = status_code


def _readyz_with_inventory(get):
    app = create_app()
    client = TestClient(app)
    with patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=get)) as mocked:
        resp = client.get("/readyz")
    return resp, mocked


def test_readyz_ready_when_inventory_healthz_answers_200():
    resp, mocked = _readyz_with_inventory(lambda url, **kw: _Resp(200))
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready", "checks": {"inventory_api": True}}
    assert mocked.call_args.args[0].endswith("/healthz")


def test_readyz_503_when_inventory_unhealthy():
    resp, _ = _readyz_with_inventory(lambda url, **kw: _Resp(503))
    assert resp.status_code == 503
    assert resp.json()["checks"]["inventory_api"] is False


def test_readyz_503_when_inventory_down():
    def refuse(url, **kw):
        raise ConnectionError("connection refused")
    resp, _ = _readyz_with_inventory(refuse)
    assert resp.status_code == 503
    assert resp.json()["status"] == "not ready"
