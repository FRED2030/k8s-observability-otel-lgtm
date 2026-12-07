"""Inventory service: holds stock levels and reserves items for orders."""

import logging

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import chaos, telemetry

telemetry.setup()
log = logging.getLogger("inventory")

app = FastAPI(title="Lumen inventory")
telemetry.instrument(app)
app.include_router(chaos.router)

INITIAL_STOCK = {
    "keyboard": 1_000_000,
    "mouse": 1_000_000,
    "monitor": 500_000,
    "laptop": 100_000,
    "headset": 0,  # always out of stock, so 409s show up in the data
}
stock = dict(INITIAL_STOCK)


class Reservation(BaseModel):
    item: str
    qty: int = Field(ge=1, le=10)


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@app.get("/stock/{item}")
async def get_stock(item: str) -> dict:
    await chaos.maybe_misbehave()
    if item not in stock:
        raise HTTPException(status_code=404, detail="unknown item")
    return {"item": item, "available": stock[item]}


@app.post("/reserve")
async def reserve(reservation: Reservation) -> dict:
    await chaos.maybe_misbehave()
    if reservation.item not in stock:
        raise HTTPException(status_code=404, detail="unknown item")
    if stock[reservation.item] < reservation.qty:
        log.warning("out of stock", extra={"item": reservation.item, "qty": reservation.qty})
        raise HTTPException(status_code=409, detail="out of stock")
    stock[reservation.item] -= reservation.qty
    log.info("reserved", extra={"item": reservation.item, "qty": reservation.qty})
    return {"item": reservation.item, "reserved": reservation.qty, "remaining": stock[reservation.item]}
