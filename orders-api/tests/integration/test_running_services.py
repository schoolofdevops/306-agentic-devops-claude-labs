"""Integration tests against the RUNNING services (compose.yaml), over HTTP.

ORDERS_URL and INVENTORY_URL come from the environment; without them the tests are skipped.
    docker compose up -d --build --wait
    ORDERS_URL=http://127.0.0.1:8080 INVENTORY_URL=http://127.0.0.1:8081 pytest orders-api/tests/integration
"""
import os

import httpx
import pytest

ORDERS_URL = os.environ.get("ORDERS_URL")
INVENTORY_URL = os.environ.get("INVENTORY_URL")

pytestmark = pytest.mark.skipif(
    not (ORDERS_URL and INVENTORY_URL), reason="ORDERS_URL and INVENTORY_URL are not set"
)

PRODUCT = "PROD-010"


@pytest.fixture
def orders():
    with httpx.Client(base_url=ORDERS_URL, timeout=30) as c:
        yield c


@pytest.fixture
def inventory():
    with httpx.Client(base_url=INVENTORY_URL, timeout=30) as c:
        yield c


def stock(inventory, product=PRODUCT):
    r = inventory.get(f"/api/v1/products/{product}")
    assert r.status_code == 200
    return r.json()["stock"]


def test_order_reserves_stock(orders, inventory):
    before = stock(inventory)
    r = orders.post("/api/v1/orders", json={"product_id": PRODUCT, "quantity": 2})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "completed"
    assert stock(inventory) == before - 2


def test_order_larger_than_stock_is_refused(orders, inventory):
    before = stock(inventory)
    r = orders.post("/api/v1/orders", json={"product_id": PRODUCT, "quantity": before + 1})
    assert r.status_code == 409
    assert stock(inventory) == before


def test_new_order_is_listed_and_has_a_receipt(orders):
    created = orders.post("/api/v1/orders", json={"product_id": PRODUCT, "quantity": 1})
    assert created.status_code == 201, created.text
    order_id = created.json()["id"]

    listed = orders.get("/api/v1/orders", params={"limit": 100}).json()
    assert order_id in [o["id"] for o in listed]

    receipt = orders.get(f"/api/v1/orders/{order_id}/receipt")
    assert receipt.status_code == 200
    assert f"Order {order_id}" in receipt.text
    assert PRODUCT in receipt.text


def test_inventory_failure_is_reported_not_hidden(orders, inventory):
    # Make every inventory call fail (admin fault injection), always restore it.
    r = inventory.post("/admin/faults", json={"enabled": True, "error_rate": 1.0})
    assert r.status_code < 300, r.text
    try:
        resp = orders.post("/api/v1/orders", json={"product_id": PRODUCT, "quantity": 1})
        assert resp.status_code == 503
        assert "inventory" in resp.json()["detail"]
    finally:
        inventory.delete("/admin/faults")
    # and it recovers
    ok = orders.post("/api/v1/orders", json={"product_id": PRODUCT, "quantity": 1})
    assert ok.status_code == 201
