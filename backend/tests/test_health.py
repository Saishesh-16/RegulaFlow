"""Tests for the health endpoint and application metadata.

These tests exercise the real FastAPI application object through
``TestClient`` (which is backed by HTTPX). The health endpoint itself is
never mocked.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.core.config import API_VERSION, SERVICE_NAME
from app.main import app
from fastapi.testclient import TestClient


@pytest.fixture()
def client() -> Iterator[TestClient]:
    """Yield a TestClient bound to the real application instance."""
    with TestClient(app) as test_client:
        yield test_client


def test_health_endpoint_returns_http_200(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200


def test_health_endpoint_reports_healthy_status(client: TestClient) -> None:
    payload = client.get("/api/v1/health").json()

    assert payload["status"] == "healthy"


def test_health_endpoint_reports_service_name(client: TestClient) -> None:
    payload = client.get("/api/v1/health").json()

    assert payload["service"] == SERVICE_NAME
    assert payload["service"] == "regulaflow-api"


def test_health_endpoint_reports_version(client: TestClient) -> None:
    payload = client.get("/api/v1/health").json()

    assert payload["version"] == API_VERSION
    assert payload["version"] == "0.1.0"


def test_application_metadata_is_configured() -> None:
    assert app.title == "RegulaFlow API"
    assert app.version == API_VERSION
