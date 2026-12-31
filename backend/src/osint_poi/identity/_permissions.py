"""Roles, permissions and the SEC-01 matrix between them.

Endpoints check permissions, never role names, so a later change to who may do
what is an edit to ROLE_PERMISSIONS alone. Roles come from a token claim mapped
from the identity provider's groups (ADR-0007), never from our own database.
"""

from collections.abc import Iterable, Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from osint_poi.identity._tokens import Principal


class Role(StrEnum):
    ANALYST = "analyst"
    REVIEWER_LEAD = "reviewer_lead"
    AUDITOR_DPO = "auditor_dpo"
    ADMIN = "admin"


class Permission(StrEnum):
    CASE_CREATE = "case:create"
    CASE_EXECUTE = "case:execute"
    CASE_READ = "case:read"
    """Raw case intelligence: results, graph, evidence."""
    LEGAL_BASIS_READ = "case:read-legal-basis"
    """A case's lawful basis and justification, without its intelligence."""
    CASE_UNLOCK_RESTRICTED = "case:unlock-restricted"
    PIVOT_APPROVE_DEEP = "pivot:approve-deep"
    """Approve pivots of hop 3 and beyond (TR-ING-02)."""
    DOSSIER_APPROVE = "dossier:approve"
    AUDIT_READ = "audit:read"
    CONNECTOR_CONFIGURE = "connector:configure"
    SYSTEM_CONFIGURE = "system:configure"
    SYSTEM_DIAGNOSE = "system:diagnose"
    """Operational checks such as the Temporal ping."""


_P = Permission

# SEC-01. Assignment to specific cases and CONFIDENTIAL ACLs (SEC-02) narrow
# these further in the case service; this matrix is the upper bound.
ROLE_PERMISSIONS: Mapping[Role, frozenset[Permission]] = MappingProxyType(
    {
        # Create and execute assigned cases.
        Role.ANALYST: frozenset(
            {_P.CASE_CREATE, _P.CASE_EXECUTE, _P.CASE_READ, _P.LEGAL_BASIS_READ}
        ),
        # Approve deep-dive hops, unlock restricted cases, approve final dossiers.
        Role.REVIEWER_LEAD: frozenset(
            {
                _P.CASE_READ,
                _P.LEGAL_BASIS_READ,
                _P.PIVOT_APPROVE_DEEP,
                _P.CASE_UNLOCK_RESTRICTED,
                _P.DOSSIER_APPROVE,
            }
        ),
        # Audit logs and legal-basis justifications, no raw case intelligence.
        Role.AUDITOR_DPO: frozenset({_P.AUDIT_READ, _P.LEGAL_BASIS_READ}),
        # Connector and system configuration only: no case access at all.
        Role.ADMIN: frozenset({_P.CONNECTOR_CONFIGURE, _P.SYSTEM_CONFIGURE, _P.SYSTEM_DIAGNOSE}),
    }
)

DEFAULT_ROLE_MAPPING: Mapping[str, Role] = MappingProxyType(
    {
        "analysts": Role.ANALYST,
        "reviewers": Role.REVIEWER_LEAD,
        "auditors": Role.AUDITOR_DPO,
        "admins": Role.ADMIN,
    }
)
"""Identity-provider group name to role, matching the dev Keycloak realm."""


def parse_role_mapping(raw: Mapping[str, str]) -> dict[str, Role]:
    """Validate a group-to-role mapping from settings. Unknown role names raise ValueError."""
    try:
        return {group: Role(role) for group, role in raw.items()}
    except ValueError as exc:
        valid = ", ".join(role.value for role in Role)
        message = f"invalid role in OIDC role mapping ({exc}); valid roles: {valid}"
        raise ValueError(message) from exc


class PermissionDeniedError(Exception):
    def __init__(self, permission: Permission) -> None:
        super().__init__(f"Missing permission: {permission}")
        self.permission = permission


def permissions_for(roles: Iterable[Role]) -> frozenset[Permission]:
    """Union of the permissions of every role held."""
    granted: set[Permission] = set()
    for role in roles:
        granted |= ROLE_PERMISSIONS[role]
    return frozenset(granted)


def roles_from_claim(claim: object, mapping: Mapping[str, Role]) -> frozenset[Role]:
    """Roles for a token's groups claim. Unknown groups are ignored.

    Accepts a list of group names or a single name. A group is looked up as
    given, so full paths can be mapped, then without a leading "/" (Keycloak's
    full group path). Anything else yields no roles.
    """
    if isinstance(claim, str):
        claim = [claim]
    if not isinstance(claim, list):
        return frozenset()
    roles = {
        mapping.get(group, mapping.get(group.removeprefix("/")))
        for group in claim
        if isinstance(group, str)
    }
    return frozenset(role for role in roles if role is not None)


def authorize(principal: "Principal", permission: Permission) -> None:
    """Raise PermissionDeniedError unless the principal holds the permission."""
    if permission not in principal.permissions:
        raise PermissionDeniedError(permission)
