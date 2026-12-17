from fastapi.testclient import TestClient
from src.main import create_app


def test_metrics_count_success_and_failure_by_route_template():
    client = TestClient(create_app(), raise_server_exceptions=False)
    assert client.get("/healthz").status_code == 200
    assert client.post("/api/v1/orders", json={}).status_code == 422
    assert client.get("/api/v1/shipping/quote?zone=nowhere&weight_kg=1").status_code == 404
    body = client.get("/metrics").text
    assert 'http_requests_total{method="GET",route="/healthz",status="200"}' in body
    assert 'http_requests_total{method="POST",route="/api/v1/orders",status="422"}' in body
    assert 'http_request_duration_seconds_count{method="GET",route="/api/v1/shipping/quote"}' in body


def test_error_series_exist_before_the_first_error():
    client = TestClient(create_app(), raise_server_exceptions=False)
    body = client.get("/metrics").text
    assert 'http_requests_total{method="POST",route="/api/v1/orders",status="503"} 0.0' in body
