"""Process-level health endpoint.

This endpoint reports only that the API process itself is serving requests.
It deliberately does not claim anything about PostgreSQL, Redis, or AI
services; infrastructure-aware health checks arrive with later phases that
actually wire those dependencies.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import API_VERSION, SERVICE_NAME


class HealthResponse(BaseModel):
    """Payload returned by the health endpoint."""

    status: Literal["healthy"]
    service: str
    version: str


router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def read_health() -> HealthResponse:
    """Report process-level service health."""
    return HealthResponse(
        status="healthy",
        service=SERVICE_NAME,
        version=API_VERSION,
    )
