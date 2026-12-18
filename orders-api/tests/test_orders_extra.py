from datetime import datetime
from types import SimpleNamespace
from fastapi.testclient import TestClient
from src.main import create_app
from src.database import get_db


class FakeResult:
    def __init__(self, rows):
        self._rows = rows
    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None
    def mappings(self):
        return SimpleNamespace(all=lambda: self._rows)


class FakeSession:
    def __init__(self, rows):
        self.rows = rows
    async def execute(self, *args, **kwargs):
        return FakeResult(self.rows)


def client_with(rows):
    app = create_app()
    async def fake_db():
        yield FakeSession(rows)
    app.dependency_overrides[get_db] = fake_db
    return TestClient(app)


def test_receipt_is_html_with_order_details():
    order = SimpleNamespace(id=7, product_id="PROD-001", quantity=2, status="completed",
                            created_at=datetime(2026, 12, 1), customer_note=None)
    resp = client_with([order]).get("/api/v1/orders/7/receipt")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert "PROD-001" in resp.text and "Order 7" in resp.text


def test_receipt_escapes_the_note():
    order = SimpleNamespace(id=7, product_id="PROD-001", quantity=2, status="completed",
                            created_at=datetime(2026, 12, 1), customer_note=None)
    resp = client_with([order]).get("/api/v1/orders/7/receipt", params={"note": "<script>alert(1)</script>"})
    assert "<script>" not in resp.text
    assert "&lt;script&gt;" in resp.text


def test_search_binds_the_product_as_a_parameter():
    captured = []

    class Spy(FakeSession):
        async def execute(self, query, params=None):
            captured.append((str(query), params))
            return FakeResult([])

    app = create_app()
    async def fake_db():
        yield Spy([])
    app.dependency_overrides[get_db] = fake_db
    payload = "x' OR '1'='1"
    TestClient(app).get("/api/v1/orders/search", params={"product": payload})
    sql, params = captured[0]
    assert payload not in sql
    assert params == {"product": payload}


def test_receipt_missing_order_is_404():
    assert client_with([]).get("/api/v1/orders/99/receipt").status_code == 404


def test_search_requires_a_product():
    assert client_with([]).get("/api/v1/orders/search").status_code == 422


def test_search_returns_matching_orders():
    rows = [{"id": 1, "product_id": "PROD-001", "quantity": 1, "status": "completed"}]
    resp = client_with(rows).get("/api/v1/orders/search", params={"product": "PROD-001"})
    assert resp.status_code == 200
    assert resp.json() == rows


def test_shipping_quote_endpoint():
    resp = client_with([]).get("/api/v1/shipping/quote", params={"zone": "domestic", "weight_kg": 1})
    assert resp.status_code == 200
    assert resp.json()["cost"] > 0
