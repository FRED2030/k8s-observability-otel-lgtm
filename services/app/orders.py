"""Orders service: the public API. Every order calls the inventory service,
so one request produces a distributed trace across two services."""

import logging
import os
import uuid

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import chaos, telemetry

telemetry.setup()
log = logging.getLogger("orders")

app = FastAPI(title="Lumen orders")
telemetry.instrument(app)
app.include_router(chaos.router)

INVENTORY_URL = os.getenv("INVENTORY_URL", "http://localhost:8001")
client = httpx.AsyncClient(base_url=INVENTORY_URL, timeout=2.0)


class OrderRequest(BaseModel):
    item: str
    qty: int = Field(ge=1, le=10)


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@app.post("/orders", status_code=201)
async def create_order(order: OrderRequest) -> dict:
    await chaos.maybe_misbehave()
    try:
        resp = await client.post("/reserve", json=order.model_dump())
    except httpx.HTTPError as exc:
        log.error("inventory unreachable", extra={"item": order.item, "error": str(exc)})
        raise HTTPException(status_code=502, detail="inventory unavailable") from exc

    if resp.status_code == 404:
        raise HTTPException(status_code=404, detail="unknown item")
    if resp.status_code == 409:
        raise HTTPException(status_code=409, detail="out of stock")
    if resp.status_code >= 500:
        log.error("inventory failed", extra={"item": order.item, "status": resp.status_code})
        raise HTTPException(status_code=502, detail="inventory error")

    order_id = str(uuid.uuid4())
    log.info("order confirmed", extra={"order_id": order_id, "item": order.item, "qty": order.qty})
    return {"order_id": order_id, "item": order.item, "qty": order.qty, "status": "confirmed"}
