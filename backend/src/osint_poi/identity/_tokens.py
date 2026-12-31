"""Bearer-token verification for the API (SEC-01, ADR-0007).

Tokens are OIDC access tokens from the identity provider. A token is accepted
only if its signature checks out against the provider's published keys, its
issuer, audience and expiry are right, and its `amr` claim shows a second factor.
"""

import http.client
import json
import logging
import math
import threading
import time
import urllib.error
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


class _KeySet:
    """The provider's published signing keys, fetched again when they expire.

    While the provider is unreachable the last keys stay in use for a bounded
    time, so its restart does not refuse every valid token. A provider that
    answers is believed, also when it answers that there are no keys any more.

    PyJWKClient only fetches and parses here. Its own caches either never expire
    (cache_keys) or would cache the fallback as if it were fresh.
    """

    LIFESPAN_SECONDS = 300
    MAX_STALE_SECONDS = 900
    # After a failure, only one request per interval waits for the provider.
    RETRY_SECONDS = 15
    # An unknown key id asks for the keys again, but tokens with made-up ids
    # must not become a request to the provider each.
    UNKNOWN_KEY_COOLDOWN_SECONDS = 30

    def __init__(self, uri: str, timeout_seconds: float) -> None:
        self._client = jwt.PyJWKClient(uri, cache_jwk_set=False, timeout=timeout_seconds)
        self._lock = threading.Lock()
        self._keys: dict[str | None, jwt.PyJWK] | None = None
        self._fetched_at = -math.inf
        self._retry_at = -math.inf

    def get(self, kid: str) -> jwt.PyJWK:
        with self._lock:
            age = time.monotonic() - self._fetched_at
            unknown = self._keys is None or kid not in self._keys
            if age >= self.LIFESPAN_SECONDS or (
                unknown and age >= self.UNKNOWN_KEY_COOLDOWN_SECONDS
            ):
                self._refresh()
            if self._keys is None:
                raise LookupError("the identity provider's keys are unavailable")
            if kid not in self._keys:
                raise LookupError("the identity provider has no such key")
            return self._keys[kid]

    def _refresh(self) -> None:
        """Fetch the keys; on failure keep the old ones if they may still be used."""
        if time.monotonic() >= self._retry_at:
            try:
                keys = self._client.get_signing_keys()
            except (jwt.PyJWTError, OSError, ValueError) as exc:
                self._retry_at = time.monotonic() + self.RETRY_SECONDS
                logger.warning("cannot fetch the identity provider's keys: %s", exc)
                if not _is_outage(exc):
                    self._keys = None
            else:
                self._keys = {key.key_id: key for key in keys}
                self._fetched_at = time.monotonic()
        if time.monotonic() - self._fetched_at >= self.MAX_STALE_SECONDS:
            self._keys = None


def _is_outage(error: Exception) -> bool:
    """Whether the provider gave no answer, rather than one we can't use."""
    cause = error.__cause__ if isinstance(error, jwt.PyJWKClientConnectionError) else error
    if isinstance(cause, urllib.error.HTTPError):
        return cause.code >= 500
    return isinstance(cause, OSError | http.client.HTTPException)


class OidcDiscoveryKeyResolver:
    """Finds the provider's signing keys through OIDC discovery, then caches them.

    Discovery runs on first use, not at construction, so the API starts even if
    the identity provider is down. Unknown key ids trigger one JWKS refetch, so
    key rotation at the provider needs no restart. A key the provider withdraws
    stops being accepted once the cached JWKS expires, or within 15 minutes if
    the provider is unreachable.
    """

    def __init__(self, issuer: str, timeout_seconds: float = 5.0) -> None:
        self._issuer = issuer.rstrip("/")
        self._timeout = timeout_seconds
        self._keys: _KeySet | None = None
        self._lock = threading.Lock()

    def __call__(self, kid: str | None) -> SigningKey:
        if kid is None:
            raise LookupError("token has no key id")
        return self._key_set().get(kid)

    def _key_set(self) -> _KeySet:
        with self._lock:
            if self._keys is None:
                discovery = fetch_discovery_document(self._issuer, self._timeout)
                if discovery.get("issuer", "").rstrip("/") != self._issuer:
                    raise LookupError("discovery document is for a different issuer")
                self._keys = _KeySet(discovery["jwks_uri"], self._timeout)
            return self._keys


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
