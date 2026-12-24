import asyncio
from collections.abc import Awaitable, Callable

from fastapi.testclient import TestClient

from osint_poi.app import create_app
from osint_poi.settings import Settings

Check = Callable[[], Awaitable[None]]


async def up() -> None:
    return None


async def down() -> None:
    raise ConnectionRefusedError("postgres://osint:osint-dev@db:5432 refused")


async def hangs() -> None:
    await asyncio.sleep(10)


def client_with(checks: dict[str, Check]) -> TestClient:
    settings = Settings(readiness_timeout_seconds=0.2)
    return TestClient(create_app(settings=settings, checks=checks))


def test_ready_when_every_dependency_is_up() -> None:
    response = client_with({"postgres": up, "redis": up}).get("/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["dependencies"]["postgres"]["status"] == "up"
    assert body["dependencies"]["redis"]["status"] == "up"


def test_not_ready_with_503_when_a_dependency_is_down() -> None:
    response = client_with({"postgres": down, "redis": up}).get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["dependencies"]["postgres"]["status"] == "down"
    assert body["dependencies"]["redis"]["status"] == "up"


def test_errors_report_the_exception_type_without_leaking_details() -> None:
    response = client_with({"postgres": down}).get("/health/ready")

    postgres = response.json()["dependencies"]["postgres"]
    assert postgres["error"] == "ConnectionRefusedError"
    assert "osint-dev" not in response.text


def test_a_hanging_dependency_times_out_as_down() -> None:
    response = client_with({"temporal": hangs}).get("/health/ready")

    assert response.status_code == 503
    assert response.json()["dependencies"]["temporal"]["error"] == "timeout"
