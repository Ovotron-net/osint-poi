"""Readiness against the real compose services: docker compose up -d --wait."""

import pytest
from fastapi.testclient import TestClient

from osint_poi.app import create_app

pytestmark = pytest.mark.integration


def test_all_compose_dependencies_are_ready() -> None:
    response = TestClient(create_app()).get("/health/ready")

    body = response.json()
    assert response.status_code == 200, body
    assert set(body["dependencies"]) == {
        "postgres",
        "temporal",
        "redis",
        "object_store",
        "identity_provider",
    }
