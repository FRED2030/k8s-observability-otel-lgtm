"""Fault injection, used to prove that alerts fire when an SLO is at risk."""

import asyncio
import os
import random

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field


class ChaosSettings(BaseModel):
    error_rate: float = Field(0.0, ge=0.0, le=1.0, description="Share of requests that fail with 503")
    latency_ms: int = Field(0, ge=0, le=10_000, description="Extra latency added to every request")


state = ChaosSettings(
    error_rate=float(os.getenv("CHAOS_ERROR_RATE", "0")),
    latency_ms=int(os.getenv("CHAOS_LATENCY_MS", "0")),
)

router = APIRouter()


@router.get("/chaos")
def get_chaos() -> ChaosSettings:
    return state


@router.put("/chaos")
def set_chaos(settings: ChaosSettings) -> ChaosSettings:
    state.error_rate = settings.error_rate
    state.latency_ms = settings.latency_ms
    return state


async def maybe_misbehave() -> None:
    if state.latency_ms:
        await asyncio.sleep(state.latency_ms / 1000)
    if state.error_rate and random.random() < state.error_rate:
        raise HTTPException(status_code=503, detail="injected failure")
