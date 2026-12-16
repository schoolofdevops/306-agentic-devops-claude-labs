"""Integration tests: run against live services. Set ORDERS_URL and INVENTORY_URL; skipped otherwise."""
import os

import httpx
import pytest

ORDERS = os.environ.get("ORDERS_URL")
INVENTORY = os.environ.get("INVENTORY_URL")
pytestmark = pytest.mark.skipif(not ORDERS or not INVENTORY, reason="needs ORDERS_URL and INVENTORY_URL")


def test_ready_after_migration():
    body = httpx.get(f"{ORDERS}/readyz").json()
    assert body["status"] == "ready", body


def test_order_reserves_stock():
    before = httpx.get(f"{INVENTORY}/api/v1/products/PROD-001").json()["stock"]
    resp = httpx.post(f"{ORDERS}/api/v1/orders", json={"product_id": "PROD-001", "quantity": 2})
    assert resp.status_code == 201, resp.text
    after = httpx.get(f"{INVENTORY}/api/v1/products/PROD-001").json()["stock"]
    assert after == before - 2


def test_order_more_than_stock_is_refused():
    resp = httpx.post(f"{ORDERS}/api/v1/orders", json={"product_id": "PROD-001", "quantity": 10_000_000})
    assert resp.status_code == 409


def test_new_order_is_listed_and_has_a_receipt():
    created = httpx.post(f"{ORDERS}/api/v1/orders", json={"product_id": "PROD-002", "quantity": 1}).json()
    listed = httpx.get(f"{ORDERS}/api/v1/orders").json()
    assert any(o["id"] == created["id"] for o in listed)
    receipt = httpx.get(f"{ORDERS}/api/v1/orders/{created['id']}/receipt")
    assert receipt.status_code == 200 and "PROD-002" in receipt.text


def test_inventory_failure_is_reported_not_hidden():
    httpx.post(f"{INVENTORY}/admin/faults", json={"enabled": True, "error_rate": 1.0})
    try:
        resp = httpx.post(f"{ORDERS}/api/v1/orders", json={"product_id": "PROD-001", "quantity": 1}, timeout=30)
        assert resp.status_code == 503
    finally:
        httpx.delete(f"{INVENTORY}/admin/faults")
