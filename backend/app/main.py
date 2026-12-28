"""FastAPI application entry point for RegulaFlow."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes import (
    a2a,
    approvals,
    audit,
    automation,
    compliance,
    health,
    library,
    meta,
    obligations,
)
from app.core.bootstrap import bootstrap_database
from app.core.config import API_VERSION, SERVICE_NAME

API_DESCRIPTION = (
    "RegulaFlow is a multi-tenant regulatory intelligence and banking "
    "compliance platform. It turns regulatory publications into traceable "
    "obligations, controls, evidence-backed assessments, human-approved "
    "changes and auditable automation runs. The deterministic compliance "
    "skills are also exposed over the A2A (Agent2Agent) protocol: see the "
    "Agent Card at /.well-known/agent-card.json and the JSON-RPC endpoint at "
    "/a2a/v1."
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Prepare the local development database and demo data on startup."""
    bootstrap_database()
    yield


app = FastAPI(
    title="RegulaFlow API",
    version=API_VERSION,
    summary=f"{SERVICE_NAME} — regulatory intelligence and compliance service",
    description=API_DESCRIPTION,
    lifespan=lifespan,
)

app.include_router(health.router, prefix="/api/v1")
app.include_router(meta.router, prefix="/api/v1")
app.include_router(library.router, prefix="/api/v1")
app.include_router(obligations.router, prefix="/api/v1")
app.include_router(compliance.router, prefix="/api/v1")
app.include_router(approvals.router, prefix="/api/v1")
app.include_router(automation.router, prefix="/api/v1")
app.include_router(audit.router, prefix="/api/v1")

# A2A (Agent2Agent) v1.0: public Agent Card and JSON-RPC endpoint at the root.
app.include_router(a2a.router)

# Serve the built web interface when present (production image). Mounted last so
# the API, A2A and documentation routes above take precedence.
WEB_DIST = Path(__file__).resolve().parents[2] / "frontend" / "regulaflow-ui" / "dist"
if WEB_DIST.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
