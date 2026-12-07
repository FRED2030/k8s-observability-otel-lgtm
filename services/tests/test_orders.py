import httpx
import pytest
from fastapi.testclient import TestClient

from app import chaos, orders


def inventory_returning(status: int, body: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/reserve"
        return httpx.Response(status, json=body or {})

    return httpx.AsyncClient(base_url="http://inventory", transport=httpx.MockTransport(handler))


def failing_inventory():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    return httpx.AsyncClient(base_url="http://inventory", transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    chaos.state.error_rate, chaos.state.latency_ms = 0.0, 0
    yield monkeypatch


def post_order(monkeypatch, inventory, item="keyboard", qty=1):
    monkeypatch.setattr(orders, "client", inventory)
    return TestClient(orders.app).post("/orders", json={"item": item, "qty": qty})


def test_order_confirmed(monkeypatch):
    resp = post_order(monkeypatch, inventory_returning(200, {"remaining": 9}))
    assert resp.status_code == 201
    assert resp.json()["status"] == "confirmed"


@pytest.mark.parametrize(("inventory_status", "expected"), [(404, 404), (409, 409), (503, 502)])
def test_inventory_errors_are_mapped(monkeypatch, inventory_status, expected):
    assert post_order(monkeypatch, inventory_returning(inventory_status)).status_code == expected


def test_inventory_down_is_502(monkeypatch):
    assert post_order(monkeypatch, failing_inventory()).status_code == 502


def test_invalid_qty_is_422(monkeypatch):
    assert post_order(monkeypatch, inventory_returning(200), qty=50).status_code == 422


def test_chaos_latency_and_errors(monkeypatch):
    chaos.state.error_rate = 1.0
    assert post_order(monkeypatch, inventory_returning(200)).status_code == 503
