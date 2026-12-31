"""The SEC-01 role/permission matrix and how token claims map onto roles."""

import pytest

from osint_poi.identity import (
    DEFAULT_ROLE_MAPPING,
    Permission,
    PermissionDeniedError,
    Principal,
    Role,
    authorize,
    parse_role_mapping,
    permissions_for,
    roles_from_claim,
)

P = Permission

# Written out independently of the implementation: changing who may do what
# must be a deliberate edit here too (SEC-01).
EXPECTED: dict[Role, set[Permission]] = {
    Role.ANALYST: {P.CASE_CREATE, P.CASE_EXECUTE, P.CASE_READ, P.LEGAL_BASIS_READ},
    Role.REVIEWER_LEAD: {
        P.CASE_READ,
        P.LEGAL_BASIS_READ,
        P.PIVOT_APPROVE_DEEP,
        P.CASE_UNLOCK_RESTRICTED,
        P.DOSSIER_APPROVE,
    },
    Role.AUDITOR_DPO: {P.AUDIT_READ, P.LEGAL_BASIS_READ},
    Role.ADMIN: {P.CONNECTOR_CONFIGURE, P.SYSTEM_CONFIGURE, P.SYSTEM_DIAGNOSE},
}


@pytest.mark.parametrize("role", list(Role))
@pytest.mark.parametrize("permission", list(Permission))
def test_matrix(role: Role, permission: Permission) -> None:
    assert (permission in permissions_for({role})) == (permission in EXPECTED[role])


def test_every_role_and_permission_is_covered() -> None:
    assert set(EXPECTED) == set(Role)
    assert set().union(*EXPECTED.values()) == set(Permission)


def test_auditor_and_admin_never_see_case_intelligence() -> None:
    for role in (Role.AUDITOR_DPO, Role.ADMIN):
        assert P.CASE_READ not in permissions_for({role})


def test_multiple_roles_combine() -> None:
    combined = permissions_for({Role.ANALYST, Role.AUDITOR_DPO})

    assert combined == EXPECTED[Role.ANALYST] | EXPECTED[Role.AUDITOR_DPO]


def test_no_roles_means_no_permissions() -> None:
    assert permissions_for(set()) == frozenset()


MAPPING = {"analysts": Role.ANALYST, "auditors": Role.AUDITOR_DPO}


@pytest.mark.parametrize(
    ("claim", "expected"),
    [
        pytest.param(["analysts"], {Role.ANALYST}, id="one-group"),
        pytest.param(["analysts", "auditors"], {Role.ANALYST, Role.AUDITOR_DPO}, id="two-groups"),
        pytest.param(["analysts", "marketing"], {Role.ANALYST}, id="unknown-group-ignored"),
        pytest.param(["/analysts"], {Role.ANALYST}, id="full-path-group"),
        pytest.param("analysts", {Role.ANALYST}, id="single-string"),
        pytest.param([], set(), id="empty"),
        pytest.param(None, set(), id="missing"),
        pytest.param({"analysts": True}, set(), id="wrong-type"),
        pytest.param(["Analysts"], set(), id="case-sensitive"),
    ],
)
def test_roles_from_claim(claim: object, expected: set[Role]) -> None:
    assert roles_from_claim(claim, MAPPING) == expected


def test_a_mapped_full_path_wins_over_the_name_without_the_slash() -> None:
    mapping = {"/osint/admins": Role.ADMIN, "/staff": Role.ANALYST, "staff": Role.AUDITOR_DPO}

    assert roles_from_claim(["/osint/admins"], mapping) == {Role.ADMIN}
    assert roles_from_claim(["/staff"], mapping) == {Role.ANALYST}
    assert roles_from_claim(["staff"], mapping) == {Role.AUDITOR_DPO}
    assert roles_from_claim(["/other/admins"], mapping) == set()


def _principal(*roles: Role) -> Principal:
    return Principal(
        subject="s", username=None, name=None, email=None, amr=("otp",), roles=frozenset(roles)
    )


def test_authorize_allows_a_granted_permission() -> None:
    authorize(_principal(Role.ADMIN), P.SYSTEM_DIAGNOSE)


def test_authorize_denies_a_missing_permission() -> None:
    with pytest.raises(PermissionDeniedError):
        authorize(_principal(Role.ANALYST), P.SYSTEM_DIAGNOSE)


def test_principal_exposes_its_permissions() -> None:
    assert _principal(Role.AUDITOR_DPO).permissions == EXPECTED[Role.AUDITOR_DPO]


def test_settings_default_mapping_matches_the_dev_realm_groups() -> None:
    from osint_poi.settings import Settings

    assert parse_role_mapping(Settings().oidc_role_mapping) == DEFAULT_ROLE_MAPPING


def test_unknown_role_in_mapping_is_rejected_at_startup() -> None:
    with pytest.raises(ValueError, match="valid roles"):
        parse_role_mapping({"analysts": "superuser"})
