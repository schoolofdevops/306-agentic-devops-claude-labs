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


def test_no_metrics_endpoint_yet():
    # Metrics are added in the observability module.
    app = create_app()
    client = TestClient(app)
    assert client.get("/metrics").status_code == 404


def test_readyz_reports_schema_and_inventory():
    app = create_app()
    client = TestClient(app)
    with patch("src.health.schema_version", AsyncMock(return_value=None)):
        resp = client.get("/readyz")
    assert resp.status_code == 503
    body = resp.json()
    assert body["checks"]["schema"] is False
    assert "inventory_api" in body["checks"]


def test_dashboard_serves():
    app = create_app()
    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Northstar Commerce" in resp.text
