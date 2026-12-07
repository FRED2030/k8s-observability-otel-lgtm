import pytest
from fastapi.testclient import TestClient

from app import chaos, inventory

client = TestClient(inventory.app)


@pytest.fixture(autouse=True)
def reset():
    inventory.stock.clear()
    inventory.stock.update(inventory.INITIAL_STOCK)
    chaos.state.error_rate, chaos.state.latency_ms = 0.0, 0


def test_health():
    assert client.get("/healthz").json() == {"status": "ok"}


def test_reserve_reduces_stock():
    before = inventory.stock["keyboard"]
    resp = client.post("/reserve", json={"item": "keyboard", "qty": 2})
    assert resp.status_code == 200
    assert resp.json()["remaining"] == before - 2


def test_out_of_stock_is_409():
    assert client.post("/reserve", json={"item": "headset", "qty": 1}).status_code == 409


def test_unknown_item_is_404():
    assert client.get("/stock/teapot").status_code == 404


def test_qty_is_validated():
    assert client.post("/reserve", json={"item": "mouse", "qty": 0}).status_code == 422


def test_chaos_injects_errors():
    assert client.put("/chaos", json={"error_rate": 1.0, "latency_ms": 0}).status_code == 200
    assert client.get("/stock/mouse").status_code == 503
    assert client.get("/chaos").json()["error_rate"] == 1.0
