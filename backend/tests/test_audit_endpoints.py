"""Reading the audit log over the API: Auditor/DPO only, and itself audited (#40, SEC-01/05)."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta, timezone
from typing import cast

import pytest
from fastapi.testclient import TestClient
from temporalio.client import Client

from osint_poi.app import create_app
from osint_poi.audit import AuditAction, AuditLog, AuditQuery
from osint_poi.settings import Settings
from tests.audit_helpers import RecordingAuditLog
from tests.auth_helpers import FakeIdentityProvider

AUDITOR = {"sub": "auditor-1", "groups": ["auditors"]}
CASE = uuid.UUID("7d1f0a52-9c1e-4e7e-9a55-0f7d8d1b2c3e")


@pytest.fixture
def idp() -> FakeIdentityProvider:
    return FakeIdentityProvider()


@pytest.fixture
def audit() -> RecordingAuditLog:
    return RecordingAuditLog()


@pytest.fixture
def client(idp: FakeIdentityProvider, audit: RecordingAuditLog) -> TestClient:
    app = create_app(settings=Settings(), checks={}, token_verifier=idp.verifier(), audit_log=audit)
    return TestClient(app)


async def _seed(audit: RecordingAuditLog) -> None:
    await audit.record(actor_id="alice", action=AuditAction.SYSTEM_PING, ip_address="10.0.0.1")
    await audit.record(
        actor_id="bob",
        action=AuditAction.SYSTEM_PING,
        ip_address=None,
        case_id=CASE,
        details={"workflow_id": "ping-2"},
    )


def test_auditor_reads_events_newest_first(
    client: TestClient, idp: FakeIdentityProvider, audit: RecordingAuditLog
) -> None:
    asyncio.run(_seed(audit))

    response = client.get("/audit/events", params={"limit": 2}, headers=idp.headers(**AUDITOR))

    assert response.status_code == 200
    body = response.json()
    # Newest first: this read's own event, then bob's, then (next page) alice's.
    assert [e["action"] for e in body["events"]] == ["audit.read", "system.ping"]
    assert body["events"][1] == {
        "seq": 2,
        "occurred_at": body["events"][1]["occurred_at"],
        "actor_id": "bob",
        "action": "system.ping",
        "case_id": str(CASE),
        "ip_address": None,
        "details": {"workflow_id": "ping-2"},
    }
    assert body["next_before_seq"] == 2


def test_query_parameters_become_the_search(
    client: TestClient, idp: FakeIdentityProvider, audit: RecordingAuditLog
) -> None:
    response = client.get(
        "/audit/events",
        params={
            "actor_id": "bob",
            "case_id": str(CASE),
            "action": "system.ping",
            "occurred_from": "2026-12-01T00:00:00Z",
            "occurred_to": "2026-12-02T00:00:00+02:00",
            "before_seq": 40,
            "limit": 10,
        },
        headers=idp.headers(**AUDITOR),
    )

    assert response.status_code == 200
    (query,) = audit.queries
    assert query.actor_id == "bob"
    assert query.case_id == CASE
    assert query.action == "system.ping"
    assert query.occurred_from == datetime(2026, 12, 1, tzinfo=UTC)
    assert query.occurred_to == datetime(2026, 12, 2, tzinfo=timezone(timedelta(hours=2)))
    assert query.occurred_to.utcoffset() == timedelta(hours=2)
    assert (query.before_seq, query.limit) == (40, 10)


def test_defaults_to_the_newest_page_of_fifty(
    client: TestClient, idp: FakeIdentityProvider, audit: RecordingAuditLog
) -> None:
    client.get("/audit/events", headers=idp.headers(**AUDITOR))

    assert audit.queries == [AuditQuery(limit=50)]


def test_every_read_is_audited_before_it_happens(
    client: TestClient, idp: FakeIdentityProvider, audit: RecordingAuditLog
) -> None:
    response = client.get(
        "/audit/events",
        params={"case_id": str(CASE), "action": "system.ping", "before_seq": 9},
        headers=idp.headers(**AUDITOR),
    )

    assert response.status_code == 200
    (event,) = audit.events
    assert event.actor_id == "auditor-1"
    assert event.action == "audit.read"
    assert event.ip_address == "testclient"
    # Filtering by a case files the read under that case, so "who looked at
    # this case's trail" is itself answerable.
    assert event.case_id == CASE
    assert event.details == {
        "filters": {"case_id": str(CASE), "action": "system.ping"},
        "before_seq": 9,
        "limit": 50,
    }


@pytest.mark.parametrize("groups", [["analysts"], ["reviewers"], ["admins"], []])
def test_only_audit_readers_may_read(
    client: TestClient, idp: FakeIdentityProvider, audit: RecordingAuditLog, groups: list[str]
) -> None:
    response = client.get("/audit/events", headers=idp.headers(groups=groups))

    assert response.status_code == 403
    assert response.json() == {"detail": "Missing permission: audit:read"}
    assert audit.events == []
    assert audit.queries == []


def test_reading_requires_a_token(client: TestClient) -> None:
    assert client.get("/audit/events").status_code == 401


def test_nothing_is_read_when_the_read_cannot_be_audited(idp: FakeIdentityProvider) -> None:
    audit = RecordingAuditLog(fail=True)
    app = create_app(settings=Settings(), checks={}, token_verifier=idp.verifier(), audit_log=audit)

    response = TestClient(app).get("/audit/events", headers=idp.headers(**AUDITOR))

    assert response.status_code == 503
    assert response.json() == {"detail": "Audit log unavailable"}
    assert audit.queries == []


def test_a_failed_read_is_a_503(idp: FakeIdentityProvider) -> None:
    audit = RecordingAuditLog(fail_reads=True)
    app = create_app(settings=Settings(), checks={}, token_verifier=idp.verifier(), audit_log=audit)

    response = TestClient(app).get("/audit/events", headers=idp.headers(**AUDITOR))

    assert response.status_code == 503
    assert response.json() == {"detail": "Audit log unavailable"}


@pytest.mark.parametrize(
    "params",
    [
        pytest.param({"limit": 0}, id="limit-too-small"),
        pytest.param({"limit": 201}, id="limit-too-large"),
        pytest.param({"before_seq": 0}, id="before-seq-not-positive"),
        pytest.param({"case_id": "not-a-uuid"}, id="case-not-uuid"),
        pytest.param({"action": "case.delete"}, id="unknown-action"),
        pytest.param({"occurred_from": "2026-12-01T00:00:00"}, id="naive-time"),
        pytest.param(
            {"occurred_from": "2026-12-02T00:00:00Z", "occurred_to": "2026-12-01T00:00:00Z"},
            id="from-after-to",
        ),
        pytest.param({"actor_id": "x" * 256}, id="actor-too-long"),
        pytest.param({"actor_id": "a\x00b"}, id="actor-with-nul"),
    ],
)
def test_invalid_filters_are_rejected_unaudited(
    client: TestClient,
    idp: FakeIdentityProvider,
    audit: RecordingAuditLog,
    params: dict[str, str | int],
) -> None:
    response = client.get("/audit/events", params=params, headers=idp.headers(**AUDITOR))

    assert response.status_code == 422
    assert audit.events == []
    assert audit.queries == []


def test_auditor_gets_the_action_vocabulary(client: TestClient, idp: FakeIdentityProvider) -> None:
    response = client.get("/audit/actions", headers=idp.headers(**AUDITOR))

    assert response.status_code == 200
    assert response.json() == sorted(action.value for action in AuditAction)


def test_others_do_not_get_the_action_vocabulary(
    client: TestClient, idp: FakeIdentityProvider
) -> None:
    assert client.get("/audit/actions", headers=idp.headers()).status_code == 403


@pytest.mark.parametrize(
    ("method", "path", "claims"),
    [
        ("GET", "/audit/events", AUDITOR),
        ("POST", "/orchestration/ping", {"groups": ["admins"]}),
    ],
)
def test_a_malformed_database_url_does_not_leak_its_password(
    idp: FakeIdentityProvider,
    caplog: pytest.LogCaptureFixture,
    method: str,
    path: str,
    claims: dict[str, object],
) -> None:
    # No colon after the scheme: libpq quotes the whole string back (SEC-04).
    audit = AuditLog("postgres//osint:hunter2@h/db")
    app = create_app(
        settings=Settings(),
        checks={},
        token_verifier=idp.verifier(),
        audit_log=audit,
        temporal_client=cast(Client, object()),
    )
    body = {"message": "hi"} if method == "POST" else None

    response = TestClient(app).request(method, path, headers=idp.headers(**claims), json=body)

    assert response.status_code == 503
    assert "ProgrammingError" in caplog.text
    assert "hunter2" not in caplog.text
