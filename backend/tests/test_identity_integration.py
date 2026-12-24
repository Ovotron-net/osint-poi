"""The API against the real dev Keycloak from compose.yaml (SEC-01)."""

import urllib.error

import pytest
from fastapi.testclient import TestClient

from osint_poi.app import create_app
from tests.auth_helpers import keycloak_token, totp

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("username", ["analyst", "reviewer", "auditor", "admin"])
def test_dev_users_sign_in_with_totp_and_reach_me(username: str) -> None:
    token = keycloak_token(username)

    response = TestClient(create_app(checks={})).get(
        "/me", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200, response.text
    assert response.json()["username"] == username


@pytest.mark.parametrize(
    ("username", "role"),
    [
        ("analyst", "analyst"),
        ("reviewer", "reviewer_lead"),
        ("auditor", "auditor_dpo"),
        ("admin", "admin"),
    ],
)
def test_dev_users_get_their_role_from_keycloak_groups(username: str, role: str) -> None:
    token = keycloak_token(username)

    body = (
        TestClient(create_app(checks={}))
        .get("/me", headers={"Authorization": f"Bearer {token}"})
        .json()
    )

    assert body["roles"] == [role]


def test_only_admin_may_run_the_ping() -> None:
    client = TestClient(create_app(checks={}))
    token = keycloak_token("analyst")

    response = client.post(
        "/orchestration/ping",
        json={"message": "x"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403


def test_keycloak_refuses_sign_in_without_the_second_factor() -> None:
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        keycloak_token("analyst", with_totp=False)

    assert excinfo.value.code == 400


def test_totp_matches_rfc_6238_reference_vector() -> None:
    # RFC 6238 appendix B, SHA-1 secret, T = 59 s -> 94287082 (last 6 digits).
    assert totp("12345678901234567890", at=59) == "287082"
