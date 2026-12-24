"""Bearer-token verification (SEC-01): signature, issuer, audience, expiry, MFA."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from osint_poi.identity import AuthenticationError, MfaRequiredError, Principal, Role
from tests.auth_helpers import AUDIENCE, FakeIdentityProvider

pytestmark = pytest.mark.anyio


@pytest.fixture
def idp() -> FakeIdentityProvider:
    return FakeIdentityProvider()


async def test_valid_token_yields_principal(idp: FakeIdentityProvider) -> None:
    principal = await idp.verifier().verify(idp.token())

    assert principal == Principal(
        subject="user-123",
        username="analyst",
        name="Ana Lyst",
        email="analyst@osint-poi.test",
        amr=("pwd", "otp"),
        roles=frozenset({Role.ANALYST}),
    )


async def test_audience_list_containing_ours_is_accepted(idp: FakeIdentityProvider) -> None:
    principal = await idp.verifier().verify(idp.token(aud=["account", AUDIENCE]))

    assert principal.subject == "user-123"


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"exp": int(time.time()) - 120}, id="expired"),
        pytest.param({"iss": "https://evil.test/realms/osint-poi"}, id="wrong-issuer"),
        pytest.param({"aud": "some-other-api"}, id="wrong-audience"),
        pytest.param({"sub": None}, id="no-subject"),
        pytest.param({"exp": None}, id="no-expiry"),
    ],
)
async def test_invalid_claims_are_rejected(
    idp: FakeIdentityProvider, overrides: dict[str, object]
) -> None:
    with pytest.raises(AuthenticationError):
        await idp.verifier().verify(idp.token(**overrides))


async def test_token_signed_by_another_key_is_rejected(idp: FakeIdentityProvider) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    with pytest.raises(AuthenticationError):
        await idp.verifier().verify(idp.token_signed_by(other))


async def test_unknown_key_id_is_rejected(idp: FakeIdentityProvider) -> None:
    token = jwt.encode({"sub": "x"}, idp.key, algorithm="RS256", headers={"kid": "nope"})

    with pytest.raises(AuthenticationError):
        await idp.verifier().verify(token)


@pytest.mark.parametrize("algorithm", ["none", "HS256"])
async def test_unsigned_or_symmetric_tokens_are_rejected(
    idp: FakeIdentityProvider, algorithm: str
) -> None:
    claims = jwt.decode(idp.token(), options={"verify_signature": False})
    key = "" if algorithm == "none" else "shared-secret-that-is-long-enough-for-hs256"
    forged = jwt.encode(claims, key, algorithm=algorithm, headers={"kid": idp.kid})

    with pytest.raises(AuthenticationError):
        await idp.verifier().verify(forged)


@pytest.mark.parametrize("token", ["", "not-a-jwt", "a.b.c"])
async def test_garbage_is_rejected(idp: FakeIdentityProvider, token: str) -> None:
    with pytest.raises(AuthenticationError):
        await idp.verifier().verify(token)


@pytest.mark.parametrize(
    "amr",
    [
        pytest.param(None, id="no-amr"),
        pytest.param([], id="empty"),
        pytest.param(["pwd"], id="password-only"),
        pytest.param("otp", id="not-a-list"),
    ],
)
async def test_token_without_mfa_is_rejected(idp: FakeIdentityProvider, amr: object) -> None:
    with pytest.raises(MfaRequiredError):
        await idp.verifier().verify(idp.token(amr=amr))


async def test_any_configured_mfa_method_is_accepted(idp: FakeIdentityProvider) -> None:
    principal = await idp.verifier().verify(idp.token(amr=["hwk"]))

    assert principal.amr == ("hwk",)


async def test_mfa_methods_are_configurable(idp: FakeIdentityProvider) -> None:
    with pytest.raises(MfaRequiredError):
        await idp.verifier(mfa_amr=("hwk",)).verify(idp.token(amr=["pwd", "otp"]))
