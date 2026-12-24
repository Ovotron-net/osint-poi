"""Identity, RBAC and audit logging.

Owns OIDC sign-in with MFA, the Analyst / Reviewer-Lead / Auditor-DPO / Admin
roles, and the append-only audit log (SEC-01, SEC-05).
"""

from osint_poi.identity._permissions import (
    DEFAULT_ROLE_MAPPING,
    ROLE_PERMISSIONS,
    Permission,
    PermissionDeniedError,
    Role,
    authorize,
    parse_role_mapping,
    permissions_for,
    roles_from_claim,
)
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
    "DEFAULT_ROLE_MAPPING",
    "ROLE_PERMISSIONS",
    "AuthenticationError",
    "KeyResolver",
    "MfaRequiredError",
    "OidcDiscoveryKeyResolver",
    "Permission",
    "PermissionDeniedError",
    "Principal",
    "Role",
    "TokenVerifier",
    "authorize",
    "fetch_discovery_document",
    "parse_role_mapping",
    "permissions_for",
    "roles_from_claim",
]
