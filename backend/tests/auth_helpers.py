"""A fake OIDC identity provider for unit tests: signs tokens with its own key."""

import hashlib
import hmac
import json
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from osint_poi.identity import DEFAULT_ROLE_MAPPING, TokenVerifier

ISSUER = "https://idp.test/realms/osint-poi"
AUDIENCE = "osint-poi-api"


def _new_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@dataclass
class FakeIdentityProvider:
    key: rsa.RSAPrivateKey = field(default_factory=_new_key)
    kid: str = "test-key-1"

    def token(self, **overrides: object) -> str:
        return self.token_signed_by(self.key, **overrides)

    def token_signed_by(self, key: rsa.RSAPrivateKey, **overrides: object) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": "user-123",
            "iat": now,
            "exp": now + 300,
            "amr": ["pwd", "otp"],
            "preferred_username": "analyst",
            "name": "Ana Lyst",
            "email": "analyst@osint-poi.test",
            "groups": ["analysts"],
            "jti": str(uuid.uuid4()),
        }
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, key, algorithm="RS256", headers={"kid": self.kid})

    def resolve_key(self, kid: str | None) -> rsa.RSAPublicKey:
        if kid != self.kid:
            raise LookupError(f"unknown key id {kid!r}")
        return self.key.public_key()

    def verifier(self, mfa_amr: tuple[str, ...] = ("otp", "hwk", "mfa")) -> TokenVerifier:
        return TokenVerifier(
            issuer=ISSUER,
            audience=AUDIENCE,
            mfa_amr=mfa_amr,
            key_resolver=self.resolve_key,
            roles_claim="groups",
            role_mapping=DEFAULT_ROLE_MAPPING,
        )

    def headers(self, **overrides: object) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token(**overrides)}"}


# --- The real dev Keycloak from compose.yaml (integration tests only) ---

KEYCLOAK_ISSUER = "http://127.0.0.1:8180/realms/osint-poi"
DEV_PASSWORD = "osint-dev"  # noqa: S105 - dev realm only, see keycloak/osint-poi-realm.json


def totp(secret: str, at: float | None = None) -> str:
    """RFC 6238 TOTP (HMAC-SHA1, 6 digits, 30 s), as the dev realm configures it."""
    counter = struct.pack(">Q", int(time.time() if at is None else at) // 30)
    digest = hmac.new(secret.encode(), counter, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{code % 1_000_000:06d}"


_token_cache: dict[str, tuple[str, float]] = {}


def keycloak_token(username: str, *, with_totp: bool = True) -> str:
    """Password (+ TOTP) grant against the dev realm's DEV ONLY test client.

    Keycloak rejects a TOTP code that was already used, so a second sign-in for
    the same user within 30 s fails. Fresh tokens are reused within a test run,
    and a refused sign-in is retried once in the next 30 s window (covers a code
    already spent by a previous run).
    """
    cached = _token_cache.get(username)
    if with_totp and cached and cached[1] > time.time():
        return cached[0]
    try:
        body = _password_grant(username, with_totp=with_totp)
    except urllib.error.HTTPError as exc:
        if not with_totp or exc.code != 400:
            raise
        time.sleep(30 - time.time() % 30 + 1)
        body = _password_grant(username, with_totp=with_totp)
    token: str = body["access_token"]
    if with_totp:
        _token_cache[username] = (token, time.time() + body["expires_in"] - 60)
    return token


def _password_grant(username: str, *, with_totp: bool) -> dict[str, Any]:
    form = {
        "grant_type": "password",
        "client_id": "osint-poi-dev-cli",
        "username": username,
        "password": DEV_PASSWORD,
        "scope": "openid",
    }
    if with_totp:
        form["totp"] = totp(f"osint-dev-totp-{username}")
    request = urllib.request.Request(  # noqa: S310 - fixed local URL
        f"{KEYCLOAK_ISSUER}/protocol/openid-connect/token",
        data=urllib.parse.urlencode(form).encode(),
    )
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - fixed local URL
        body: dict[str, Any] = json.load(response)
    return body
