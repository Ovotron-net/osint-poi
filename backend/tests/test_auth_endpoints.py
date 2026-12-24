"""API authentication: bearer tokens on protected routes, health stays public."""

import pytest
from fastapi.testclient import TestClient

from osint_poi.app import create_app
from osint_poi.settings import Settings
from tests.auth_helpers import FakeIdentityProvider


@pytest.fixture
def idp() -> FakeIdentityProvider:
    return FakeIdentityProvider()


@pytest.fixture
def client(idp: FakeIdentityProvider) -> TestClient:
    return TestClient(create_app(settings=Settings(), checks={}, token_verifier=idp.verifier()))


def test_me_returns_the_caller(client: TestClient, idp: FakeIdentityProvider) -> None:
    response = client.get("/me", headers=idp.headers())

    assert response.status_code == 200
    assert response.json() == {
        "subject": "user-123",
        "username": "analyst",
        "name": "Ana Lyst",
        "email": "analyst@osint-poi.test",
        "roles": ["analyst"],
        "permissions": ["case:create", "case:execute", "case:read", "case:read-legal-basis"],
    }


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="no-header"),
        pytest.param({"Authorization": "Basic dXNlcjpwYXNz"}, id="wrong-scheme"),
        pytest.param({"Authorization": "Bearer not-a-jwt"}, id="garbage"),
    ],
)
def test_me_requires_a_valid_bearer_token(client: TestClient, headers: dict[str, str]) -> None:
    response = client.get("/me", headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer")


def test_invalid_token_detail_does_not_leak_the_reason(
    client: TestClient, idp: FakeIdentityProvider
) -> None:
    response = client.get("/me", headers=idp.headers(aud="some-other-api"))

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or missing bearer token"}
    assert 'error="invalid_token"' in response.headers["www-authenticate"]


def test_token_without_mfa_gets_step_up_challenge(
    client: TestClient, idp: FakeIdentityProvider
) -> None:
    response = client.get("/me", headers=idp.headers(amr=["pwd"]))

    assert response.status_code == 401
    # RFC 9470: the client should send the user back to authenticate with MFA.
    assert 'error="insufficient_user_authentication"' in response.headers["www-authenticate"]


def test_me_works_without_a_recognised_role(client: TestClient, idp: FakeIdentityProvider) -> None:
    response = client.get("/me", headers=idp.headers(groups=["marketing"]))

    assert response.status_code == 200
    assert response.json()["roles"] == []
    assert response.json()["permissions"] == []


@pytest.mark.parametrize(
    "groups",
    [
        pytest.param(["analysts"], id="analyst"),
        pytest.param(["reviewers"], id="reviewer"),
        pytest.param(["auditors"], id="auditor"),
        pytest.param(["marketing"], id="no-recognised-role"),
        pytest.param(None, id="no-groups-claim"),
    ],
)
def test_ping_is_forbidden_without_the_diagnose_permission(
    client: TestClient, idp: FakeIdentityProvider, groups: list[str] | None
) -> None:
    response = client.post(
        "/orchestration/ping", json={"message": "hi"}, headers=idp.headers(groups=groups)
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "Missing permission: system:diagnose"}


def test_ping_requires_authentication(client: TestClient) -> None:
    response = client.post("/orchestration/ping", json={"message": "hi"})

    assert response.status_code == 401


@pytest.mark.parametrize("path", ["/health", "/health/ready"])
def test_health_endpoints_stay_public(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 200
