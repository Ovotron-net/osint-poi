"""Identity, RBAC and audit logging.

Owns OIDC sign-in with MFA, the Analyst / Reviewer-Lead / Auditor-DPO / Admin
roles, and the append-only audit log (SEC-01, SEC-05).
"""

from osint_poi.identity._tokens import (
    AuthenticationError,
    KeyResolver,
    MfaRequiredError,
    OidcDiscoveryKeyResolver,
    Principal,
    TokenVerifier,
    fetch_discovery_document,
)

__all__ = [
    "AuthenticationError",
    "KeyResolver",
    "MfaRequiredError",
    "OidcDiscoveryKeyResolver",
    "Principal",
    "TokenVerifier",
    "fetch_discovery_document",
]
