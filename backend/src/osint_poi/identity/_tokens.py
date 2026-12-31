"""Bearer-token verification for the API (SEC-01, ADR-0007).

Tokens are OIDC access tokens from the identity provider. A token is accepted
only if its signature checks out against the provider's published keys, its
issuer, audience and expiry are right, and its `amr` claim shows a second factor.
"""

import json
import logging
import threading
import time
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import anyio.to_thread
import jwt
from jwt.algorithms import AllowedPublicKeys

from osint_poi.identity._permissions import Permission, Role, permissions_for, roles_from_claim

logger = logging.getLogger(__name__)

# Asymmetric algorithms only: "none" and HMAC (shared-secret) tokens are refused.
ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384"]
REQUIRED_CLAIMS = ["exp", "iat", "iss", "aud", "sub"]
CLOCK_SKEW_SECONDS = 30

SigningKey = AllowedPublicKeys | jwt.PyJWK
KeyResolver = Callable[[str | None], SigningKey]
"""Returns the public key for a token's `kid`, or raises LookupError."""


class AuthenticationError(Exception):
    """The bearer token is missing, malformed, forged, expired or not for us."""


class MfaRequiredError(AuthenticationError):
    """The token is valid but the user did not authenticate with a second factor."""


@dataclass(frozen=True)
class Principal:
    """The authenticated caller."""

    subject: str
    username: str | None
    name: str | None
    email: str | None
    amr: tuple[str, ...]
    roles: frozenset[Role]

    @property
    def permissions(self) -> frozenset[Permission]:
        return permissions_for(self.roles)


class TokenVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        mfa_amr: Sequence[str],
        key_resolver: KeyResolver,
        roles_claim: str,
        role_mapping: Mapping[str, Role],
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._mfa_amr = frozenset(mfa_amr)
        self._resolve_key = key_resolver
        self._roles_claim = roles_claim
        self._role_mapping = dict(role_mapping)

    async def verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise AuthenticationError("malformed token") from exc
        if header.get("alg") not in ALGORITHMS:
            raise AuthenticationError(f"algorithm {header.get('alg')!r} not allowed")

        try:
            # May fetch the provider's keys over the network; keep it off the event loop.
            key = await anyio.to_thread.run_sync(self._resolve_key, header.get("kid"))
        except (LookupError, jwt.PyJWKClientError) as exc:
            raise AuthenticationError("no matching signing key") from exc

        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=ALGORITHMS,
                audience=self._audience,
                issuer=self._issuer,
                leeway=CLOCK_SKEW_SECONDS,
                options={"require": REQUIRED_CLAIMS},
            )
        except jwt.PyJWTError as exc:
            raise AuthenticationError(str(exc)) from exc

        amr = claims.get("amr")
        if (
            not isinstance(amr, list)
            or not all(isinstance(method, str) for method in amr)
            or not self._mfa_amr.intersection(amr)
        ):
            raise MfaRequiredError("token does not show multi-factor authentication")

        return Principal(
            subject=claims["sub"],
            username=claims.get("preferred_username"),
            name=claims.get("name"),
            email=claims.get("email"),
            amr=tuple(amr),
            roles=roles_from_claim(claims.get(self._roles_claim), self._role_mapping),
        )


class _KeySetClient(jwt.PyJWKClient):
    """Falls back to the last key set it fetched while the provider is unreachable.

    Without this, a provider restart would turn every valid token into a 401 as
    soon as the cached set expired. The fallback is bounded, so a withdrawn key
    cannot outlive it, and only covers connection errors: a provider that
    answers is always believed.
    """

    # PyJWKClient caches what fetch_data returns for its full lifespan, so a key
    # is trusted for at most this long plus JWKS_LIFESPAN_SECONDS: 15 minutes.
    MAX_STALE_SECONDS = 600
    RETRY_SECONDS = 15

    _last_good: dict[str, Any] | None = None
    _fetched_at = 0.0
    _retry_at = 0.0

    def fetch_data(self) -> dict[str, Any]:
        # Callers hold the client's lock, so while the provider is down only one
        # request per RETRY_SECONDS waits for it; the others are answered at once.
        now = time.monotonic()
        fallback = self._last_good if now - self._fetched_at < self.MAX_STALE_SECONDS else None
        if now < self._retry_at:
            if fallback is None:
                raise jwt.PyJWKClientConnectionError("identity provider was just unreachable")
            return fallback
        try:
            key_set: dict[str, Any] = super().fetch_data()
        except (jwt.PyJWKClientConnectionError, OSError) as exc:
            # PyJWT lets a plain OSError through, such as a connection reset.
            self._retry_at = time.monotonic() + self.RETRY_SECONDS
            if fallback is None:
                raise jwt.PyJWKClientConnectionError("identity provider unreachable") from exc
            logger.warning("identity provider unreachable; using its last known signing keys")
            return fallback
        self._last_good = key_set
        self._fetched_at = now
        return key_set


class OidcDiscoveryKeyResolver:
    """Finds the provider's signing keys through OIDC discovery, then caches them.

    Discovery runs on first use, not at construction, so the API starts even if
    the identity provider is down. Unknown key ids trigger one JWKS refetch, so
    key rotation at the provider needs no restart. A key the provider withdraws
    stops being accepted once the cached JWKS expires, or within 15 minutes if
    the provider is unreachable.
    """

    JWKS_LIFESPAN_SECONDS = 300

    def __init__(self, issuer: str, timeout_seconds: float = 5.0) -> None:
        self._issuer = issuer.rstrip("/")
        self._timeout = timeout_seconds
        self._client: _KeySetClient | None = None
        self._lock = threading.Lock()

    def __call__(self, kid: str | None) -> SigningKey:
        if kid is None:
            raise LookupError("token has no key id")
        client = self._jwks_client()
        try:
            return client.get_signing_key(kid)
        except (ValueError, jwt.PyJWKSetError) as exc:
            raise LookupError("identity provider returned an unusable key set") from exc

    def _jwks_client(self) -> jwt.PyJWKClient:
        with self._lock:
            if self._client is None:
                discovery = fetch_discovery_document(self._issuer, self._timeout)
                if discovery.get("issuer", "").rstrip("/") != self._issuer:
                    raise LookupError("discovery document is for a different issuer")
                # Never cache_keys=True: that cache has no expiry, so a revoked
                # key would be trusted until the process restarts.
                self._client = _KeySetClient(
                    discovery["jwks_uri"],
                    cache_keys=False,
                    lifespan=self.JWKS_LIFESPAN_SECONDS,
                    timeout=int(self._timeout),
                )
            return self._client


def fetch_discovery_document(issuer: str, timeout_seconds: float) -> dict[str, Any]:
    url = f"{issuer.rstrip('/')}/.well-known/openid-configuration"
    if not url.startswith(("https://", "http://")):
        raise LookupError(f"issuer must be an http(s) URL: {issuer!r}")
    try:
        with urllib.request.urlopen(url, timeout=timeout_seconds) as response:  # noqa: S310 - scheme checked above
            document = json.load(response)
    except OSError as exc:
        raise LookupError(f"cannot reach identity provider at {url}") from exc
    except ValueError as exc:  # not JSON, or not text at all
        raise LookupError(f"discovery document at {url} is not valid JSON") from exc
    if not isinstance(document, dict):
        raise LookupError(f"discovery document at {url} is not a JSON object")
    return document
