"""CORS allowlist for the static SPA's origin(s) (ADR-0005)."""

from fastapi.testclient import TestClient

from osint_poi.app import create_app
from osint_poi.settings import Settings

SPA = "https://workspace.example.test"


def client(origins: list[str]) -> TestClient:
    return TestClient(create_app(settings=Settings(cors_allowed_origins=origins), checks={}))


def preflight(test_client: TestClient, origin: str) -> dict[str, str]:
    response = test_client.options(
        "/orchestration/ping",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )
    return dict(response.headers)


def test_allowed_origin_passes_preflight_without_credentials() -> None:
    headers = preflight(client([SPA]), SPA)

    assert headers["access-control-allow-origin"] == SPA
    assert "POST" in headers["access-control-allow-methods"]
    assert "authorization" in headers["access-control-allow-headers"].lower()
    # Bearer tokens, not cookies (ADR-0005): credentials mode stays off.
    assert "access-control-allow-credentials" not in headers


def test_unlisted_origin_gets_no_cors_headers() -> None:
    headers = preflight(client([SPA]), "https://evil.example.test")

    assert "access-control-allow-origin" not in headers


def test_simple_request_from_allowed_origin_is_readable() -> None:
    response = client([SPA]).get("/health", headers={"Origin": SPA})

    assert response.headers["access-control-allow-origin"] == SPA


def test_default_allowlist_is_the_local_vite_dev_server() -> None:
    assert Settings().cors_allowed_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]
