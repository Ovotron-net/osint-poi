"""Bearer-token verification (SEC-01): signature, issuer, audience, expiry, MFA."""

import json
import socket
import struct
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import anyio
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from osint_poi.identity import (
    DEFAULT_ROLE_MAPPING,
    AuthenticationError,
    MfaRequiredError,
    OidcDiscoveryKeyResolver,
    Principal,
    Role,
    TokenVerifier,
)
from osint_poi.identity._tokens import _KeySet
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
        pytest.param([{}], id="object-entry"),
        pytest.param([["otp"]], id="nested-list"),
        pytest.param(["otp", {}], id="mixed-entries"),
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


class _Provider:
    """An identity provider over HTTP whose two documents a test can change."""

    def __init__(self, port: int) -> None:
        self.issuer = f"http://127.0.0.1:{port}"
        self.discovery: bytes = json.dumps(
            {"issuer": self.issuer, "jwks_uri": f"{self.issuer}/jwks"}
        ).encode()
        self.jwks: bytes = b'{"keys": []}'
        self.down = False
        self.answer = threading.Event()
        self.answer.set()
        self.resets = False
        self.status = 503
        self.refused = 0

    def publish(self, *idps: FakeIdentityProvider) -> None:
        keys = [
            {
                **jwt.algorithms.RSAAlgorithm.to_jwk(idp.key.public_key(), as_dict=True),
                "kid": idp.kid,
                "use": "sig",
            }
            for idp in idps
        ]
        self.jwks = json.dumps({"keys": keys}).encode()

    def verifier(self) -> TokenVerifier:
        return TokenVerifier(
            issuer=self.issuer,
            audience=AUDIENCE,
            mfa_amr=["otp"],
            key_resolver=OidcDiscoveryKeyResolver(self.issuer),
            roles_claim="groups",
            role_mapping=DEFAULT_ROLE_MAPPING,
        )


@pytest.fixture
def provider() -> Iterator[_Provider]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            served.answer.wait(timeout=5)
            if served.down:
                served.refused += 1
                if served.resets:
                    linger = struct.pack("ii", 1, 0)
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
                    self.connection.close()
                else:
                    self.send_error(served.status)
                return
            body = served.jwks if self.path == "/jwks" else served.discovery
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    served = _Provider(server.server_port)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield served
    server.shutdown()
    thread.join()
    server.server_close()


async def test_a_withdrawn_key_is_refused_once_the_key_set_expires(
    idp: FakeIdentityProvider, provider: _Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_KeySet, "LIFESPAN_SECONDS", 0.2)
    provider.publish(idp)
    verifier = provider.verifier()
    token = idp.token(iss=provider.issuer)
    await verifier.verify(token)

    provider.publish(FakeIdentityProvider(kid="replacement"))
    time.sleep(0.3)

    with pytest.raises(AuthenticationError):
        await verifier.verify(token)


@pytest.mark.parametrize(("resets", "status"), [(True, 0), (False, 503), (False, 404)])
async def test_known_keys_survive_a_short_provider_outage(
    idp: FakeIdentityProvider,
    provider: _Provider,
    monkeypatch: pytest.MonkeyPatch,
    resets: bool,
    status: int,
) -> None:
    provider.resets, provider.status = resets, status
    monkeypatch.setattr(_KeySet, "LIFESPAN_SECONDS", 0.2)
    provider.publish(idp)
    verifier = provider.verifier()
    token = idp.token(iss=provider.issuer)
    await verifier.verify(token)

    provider.down = True
    time.sleep(0.3)
    await verifier.verify(token)
    time.sleep(0.3)
    await verifier.verify(token)

    assert provider.refused == 1, "the provider was asked again before the retry interval"


async def test_known_keys_are_dropped_when_the_key_set_is_empty(
    idp: FakeIdentityProvider, provider: _Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_KeySet, "LIFESPAN_SECONDS", 0.1)
    provider.publish(idp)
    verifier = provider.verifier()
    token = idp.token(iss=provider.issuer)
    await verifier.verify(token)

    provider.publish()
    time.sleep(0.2)

    with pytest.raises(AuthenticationError):
        await verifier.verify(token)


async def test_concurrent_requests_all_get_a_rotated_key(
    idp: FakeIdentityProvider, provider: _Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_KeySet, "UNKNOWN_KEY_COOLDOWN_SECONDS", 0.1)
    provider.publish(idp)
    verifier = provider.verifier()
    await verifier.verify(idp.token(iss=provider.issuer))
    rotated = FakeIdentityProvider(kid="rotated")
    provider.publish(rotated)
    time.sleep(0.2)
    provider.answer.clear()

    async with anyio.create_task_group() as tasks:
        for _ in range(5):
            tasks.start_soon(verifier.verify, rotated.token(iss=provider.issuer))
        await anyio.sleep(0.2)
        provider.answer.set()


async def test_a_withdrawn_key_is_refused_soon_after_an_outage_ends(
    idp: FakeIdentityProvider, provider: _Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_KeySet, "LIFESPAN_SECONDS", 0.5)
    monkeypatch.setattr(_KeySet, "RETRY_SECONDS", 0.1)
    provider.publish(idp)
    verifier = provider.verifier()
    token = idp.token(iss=provider.issuer)
    await verifier.verify(token)

    provider.down = True
    time.sleep(0.6)
    await verifier.verify(token)  # the fallback, not cached as if it were fresh
    provider.down = False
    provider.publish(FakeIdentityProvider(kid="replacement"))
    time.sleep(0.2)

    with pytest.raises(AuthenticationError):
        await verifier.verify(token)


async def test_a_hanging_provider_holds_up_one_request_only(
    idp: FakeIdentityProvider, provider: _Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_KeySet, "UNKNOWN_KEY_COOLDOWN_SECONDS", 0.0)
    monkeypatch.setattr(_KeySet, "LIFESPAN_SECONDS", 0.1)
    provider.publish(idp)
    verifier = provider.verifier()
    token = idp.token(iss=provider.issuer)
    await verifier.verify(token)
    provider.answer.clear()
    time.sleep(0.2)

    done: list[str] = []

    async def verify(name: str) -> None:
        await verifier.verify(token)
        done.append(name)

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(verify, "fetching")
        await anyio.sleep(0.2)
        with anyio.fail_after(2):
            await verify("cached")
        provider.answer.set()

    assert done == ["cached", "fetching"]


async def test_requests_wait_for_the_first_keys(
    idp: FakeIdentityProvider, provider: _Provider
) -> None:
    provider.publish(idp)
    verifier = provider.verifier()
    token = idp.token(iss=provider.issuer)

    async with anyio.create_task_group() as tasks:
        for _ in range(10):
            tasks.start_soon(verifier.verify, token)


async def test_a_new_key_is_picked_up_without_a_request_per_unknown_key(
    idp: FakeIdentityProvider, provider: _Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_KeySet, "UNKNOWN_KEY_COOLDOWN_SECONDS", 0.2)
    provider.publish(idp)
    verifier = provider.verifier()
    await verifier.verify(idp.token(iss=provider.issuer))
    rotated = FakeIdentityProvider(kid="rotated")
    provider.publish(idp, rotated)

    with pytest.raises(AuthenticationError):
        await verifier.verify(rotated.token(iss=provider.issuer))
    time.sleep(0.3)

    await verifier.verify(rotated.token(iss=provider.issuer))


async def test_known_keys_are_not_trusted_through_a_long_outage(
    idp: FakeIdentityProvider, provider: _Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_KeySet, "LIFESPAN_SECONDS", 0.1)
    monkeypatch.setattr(_KeySet, "MAX_STALE_SECONDS", 0.2)
    provider.publish(idp)
    verifier = provider.verifier()
    token = idp.token(iss=provider.issuer)
    await verifier.verify(token)

    provider.down = True
    time.sleep(0.3)

    for _ in range(2):
        with pytest.raises(AuthenticationError):
            await verifier.verify(token)

    assert provider.refused == 1, "each request waited for the unreachable provider"


@pytest.mark.parametrize("body", [b"<html>", b"\xff\xfe\xfa", b"[]", b"null"])
@pytest.mark.parametrize("document", ["discovery", "jwks"])
async def test_a_broken_provider_document_is_an_authentication_error(
    idp: FakeIdentityProvider, provider: _Provider, document: str, body: bytes
) -> None:
    provider.publish(idp)
    setattr(provider, document, body)

    with pytest.raises(AuthenticationError):
        await provider.verifier().verify(idp.token(iss=provider.issuer))
