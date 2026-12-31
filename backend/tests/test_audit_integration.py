"""The audit log against real Postgres: append-only for every role (SEC-05)."""

import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import psycopg
import pytest
from fastapi.testclient import TestClient

from osint_poi.app import create_app
from osint_poi.audit import (
    AuditAction,
    AuditEvent,
    AuditLog,
    AuditQuery,
    AuditReadError,
    AuditWriteError,
)
from osint_poi.settings import Settings
from tests.auth_helpers import FakeIdentityProvider

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

APP_ROLE = "osint_app"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def as_app_role(migrated_url: str) -> Iterator[psycopg.Connection]:
    """A connection limited to the application role's privileges."""
    with psycopg.connect(migrated_url, autocommit=True) as conn:
        conn.execute(f"SET ROLE {APP_ROLE}")
        yield conn


def _insert(conn: psycopg.Connection, action: str = "system.ping") -> int:
    row = conn.execute(
        "INSERT INTO audit_events (actor_id, action) VALUES ('alice', %s) RETURNING seq",
        (action,),
    ).fetchone()
    assert row is not None
    return int(row[0])


def test_app_role_can_insert_and_read(as_app_role: psycopg.Connection) -> None:
    first = _insert(as_app_role)
    second = _insert(as_app_role)

    rows = as_app_role.execute("SELECT seq, actor_id FROM audit_events ORDER BY seq").fetchall()
    assert second > first
    assert rows == [(first, "alice"), (second, "alice")]


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("UPDATE audit_events SET action = 'tampered'", id="update"),
        pytest.param("DELETE FROM audit_events", id="delete"),
        pytest.param("TRUNCATE audit_events", id="truncate"),
        pytest.param(
            "INSERT INTO audit_events (actor_id, action, occurred_at)"
            " VALUES ('a', 'b', now() - interval '1 year')",
            id="backdated-insert",
        ),
        pytest.param(
            "INSERT INTO audit_events (seq, actor_id, action) OVERRIDING SYSTEM VALUE"
            " VALUES (1, 'a', 'b')",
            id="chosen-seq-insert",
        ),
    ],
)
def test_app_role_cannot_change_history(as_app_role: psycopg.Connection, statement: str) -> None:
    _insert(as_app_role)

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_app_role.execute(statement)


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("UPDATE audit_events SET action = 'tampered'", id="update"),
        pytest.param("DELETE FROM audit_events", id="delete"),
        pytest.param("TRUNCATE audit_events", id="truncate"),
    ],
)
def test_even_the_table_owner_cannot_change_history(
    migrated_url: str, as_app_role: psycopg.Connection, statement: str
) -> None:
    _insert(as_app_role)

    with (
        psycopg.connect(migrated_url, autocommit=True) as owner,
        pytest.raises(psycopg.errors.InsufficientPrivilege, match="append-only"),
    ):
        owner.execute(statement)

    count = as_app_role.execute("SELECT count(*) FROM audit_events").fetchone()
    assert count == (1,)


def test_details_must_be_an_object(as_app_role: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        as_app_role.execute(
            "INSERT INTO audit_events (actor_id, action, details) VALUES ('a', 'b', '[1]')"
        )


def test_inserts_are_serialised_so_seq_follows_commit_order(migrated_url: str) -> None:
    with psycopg.connect(migrated_url) as holder:
        holder.execute(f"SET ROLE {APP_ROLE}")
        _insert(holder)  # transaction left open, holding the ordering lock
        blocked: list[BaseException] = []

        def second_writer() -> None:
            try:
                with psycopg.connect(migrated_url) as other:
                    other.execute(f"SET ROLE {APP_ROLE}")
                    other.execute("SET lock_timeout = '300ms'")
                    _insert(other)
            except psycopg.errors.LockNotAvailable as exc:
                blocked.append(exc)

        thread = threading.Thread(target=second_writer)
        thread.start()
        thread.join(timeout=10)
        holder.rollback()

    assert blocked, "a second insert ran while another insert's transaction was open"


async def test_record_writes_an_event_with_database_timestamp(app_url: str) -> None:
    audit = AuditLog(app_url)
    case_id = uuid.uuid4()

    first = await audit.record(
        actor_id="subject-1",
        action=AuditAction.SYSTEM_PING,
        ip_address="203.0.113.7",
        case_id=case_id,
        details={"workflow_id": "ping-1", "n": 2},
    )
    second = await audit.record(
        actor_id="subject-1", action=AuditAction.SYSTEM_PING, ip_address="::1"
    )

    assert second.seq > first.seq
    assert second.occurred_at >= first.occurred_at
    assert first.actor_id == "subject-1"
    assert first.action == "system.ping"
    assert first.case_id == case_id
    assert first.ip_address == "203.0.113.7"
    assert first.details == {"workflow_id": "ping-1", "n": 2}
    assert second.ip_address == "::1"
    assert second.case_id is None
    assert second.details == {}
    assert await audit.read_after(0) == [first, second]
    assert await audit.read_after(first.seq) == [second]


async def test_record_drops_the_zone_of_a_link_local_peer(app_url: str) -> None:
    # Postgres inet has no zones; refusing the event would refuse the action.
    event = await AuditLog(app_url).record(
        actor_id="s", action=AuditAction.SYSTEM_PING, ip_address="fe80::1%eth0"
    )

    assert event.ip_address == "fe80::1"


async def test_record_keeps_the_event_when_the_peer_is_not_an_ip(app_url: str) -> None:
    event = await AuditLog(app_url).record(
        actor_id="s", action=AuditAction.SYSTEM_PING, ip_address="testclient"
    )

    assert event.ip_address is None


async def test_record_raises_when_the_database_is_unreachable() -> None:
    audit = AuditLog("postgresql://nobody:x@127.0.0.1:1/none", connect_timeout_seconds=1)

    with pytest.raises(AuditWriteError):
        await audit.record(actor_id="s", action=AuditAction.SYSTEM_PING, ip_address=None)


# --- Searching the log (#40) ---


async def _seed(audit: AuditLog) -> list[AuditEvent]:
    """Five events: two actors, two cases, two actions."""
    case_a, case_b = uuid.uuid4(), uuid.uuid4()
    specs = [
        ("alice", case_a, AuditAction.SYSTEM_PING),
        ("bob", case_a, AuditAction.AUDIT_READ),
        ("alice", None, AuditAction.AUDIT_READ),
        ("alice", case_b, AuditAction.SYSTEM_PING),
        ("bob", case_b, AuditAction.SYSTEM_PING),
    ]
    return [
        await audit.record(actor_id=actor, action=action, ip_address=None, case_id=case)
        for actor, case, action in specs
    ]


async def test_search_returns_newest_first(app_url: str) -> None:
    audit = AuditLog(app_url)
    events = await _seed(audit)

    page = await audit.search(AuditQuery())

    assert page.events == list(reversed(events))
    assert page.next_before_seq is None


@pytest.mark.parametrize(
    ("make_query", "expected"),
    [
        pytest.param(lambda e: AuditQuery(actor_id="alice"), [3, 2, 0], id="actor"),
        pytest.param(lambda e: AuditQuery(case_id=e[0].case_id), [1, 0], id="case"),
        pytest.param(lambda e: AuditQuery(action="audit.read"), [2, 1], id="action"),
    ],
)
async def test_search_filters_by_field(
    app_url: str,
    make_query: Callable[[list[AuditEvent]], AuditQuery],
    expected: list[int],
) -> None:
    audit = AuditLog(app_url)
    events = await _seed(audit)

    page = await audit.search(make_query(events))

    assert page.events == [events[i] for i in expected]


async def test_search_combines_filters(app_url: str) -> None:
    audit = AuditLog(app_url)
    events = await _seed(audit)

    page = await audit.search(AuditQuery(actor_id="bob", action="system.ping"))

    assert page.events == [events[4]]


async def test_search_filters_by_time_range_from_inclusive_to_exclusive(
    migrated_url: str, app_url: str
) -> None:
    # occurred_at comes from the database clock; only the table owner may
    # choose it, as here, because the test needs distinct times.
    with psycopg.connect(migrated_url, autocommit=True) as conn:
        for day in (1, 2, 3):
            conn.execute(
                "INSERT INTO audit_events (actor_id, action, occurred_at)"
                " VALUES ('alice', 'system.ping', %s)",
                (datetime(2026, 12, day, 12, tzinfo=UTC),),
            )
    audit = AuditLog(app_url)

    page = await audit.search(
        AuditQuery(
            occurred_from=datetime(2026, 12, 2, 12, tzinfo=UTC),
            occurred_to=datetime(2026, 12, 3, 12, tzinfo=UTC),
        )
    )

    assert [e.occurred_at for e in page.events] == [datetime(2026, 12, 2, 12, tzinfo=UTC)]


async def test_search_pages_with_a_seq_cursor(app_url: str) -> None:
    audit = AuditLog(app_url)
    events = await _seed(audit)

    first = await audit.search(AuditQuery(limit=2))
    # A new event between pages must not shift the older pages.
    await audit.record(actor_id="carol", action=AuditAction.SYSTEM_PING, ip_address=None)
    second = await audit.search(AuditQuery(limit=2, before_seq=first.next_before_seq))
    third = await audit.search(AuditQuery(limit=2, before_seq=second.next_before_seq))

    assert first.events == [events[4], events[3]]
    assert second.events == [events[2], events[1]]
    assert third.events == [events[0]]
    assert third.next_before_seq is None


async def test_search_has_no_next_page_when_the_last_page_is_exactly_full(app_url: str) -> None:
    audit = AuditLog(app_url)
    await _seed(audit)

    page = await audit.search(AuditQuery(limit=5))

    assert len(page.events) == 5
    assert page.next_before_seq is None


async def test_search_raises_when_the_database_is_unreachable() -> None:
    audit = AuditLog("postgresql://nobody:x@127.0.0.1:1/none", connect_timeout_seconds=1)

    with pytest.raises(AuditReadError):
        await audit.search(AuditQuery())


async def test_api_pages_through_filtered_events_and_audits_each_read(app_url: str) -> None:
    audit = AuditLog(app_url)
    events = await _seed(audit)
    idp = FakeIdentityProvider()
    app = create_app(settings=Settings(), checks={}, token_verifier=idp.verifier(), audit_log=audit)
    headers = idp.headers(sub="auditor-1", groups=["auditors"])
    case = events[0].case_id
    assert case is not None

    with TestClient(app) as client:
        first = client.get(
            "/audit/events", params={"case_id": str(case), "limit": 2}, headers=headers
        ).json()
        second = client.get(
            "/audit/events",
            params={"case_id": str(case), "limit": 2, "before_seq": first["next_before_seq"]},
            headers=headers,
        ).json()

    # The first read files itself under the case, so it is the newest match.
    assert [e["action"] for e in first["events"]] == ["audit.read", "audit.read"]
    assert first["events"][1]["seq"] == events[1].seq
    assert [e["seq"] for e in second["events"]] == [events[0].seq]
    assert second["next_before_seq"] is None
    reads = (await audit.search(AuditQuery(action="audit.read", actor_id="auditor-1"))).events
    assert [r.details for r in reversed(reads)] == [
        {"filters": {"case_id": str(case)}, "limit": 2},
        {"filters": {"case_id": str(case)}, "limit": 2, "before_seq": first["next_before_seq"]},
    ]


async def test_recording_gives_up_behind_a_stuck_writer(migrated_url: str, app_url: str) -> None:
    """An open writer holds the ordering lock; the next insert must fail closed, not hang."""
    log = AuditLog(app_url, write_timeout_seconds=0.3)
    with psycopg.connect(migrated_url) as stuck:
        _insert(stuck)  # not committed

        with pytest.raises(AuditWriteError):
            await log.record(actor_id="bob", action=AuditAction.SYSTEM_PING, ip_address=None)

        stuck.rollback()
    event = await log.record(actor_id="bob", action=AuditAction.SYSTEM_PING, ip_address=None)
    assert [e.seq for e in await log.read_after(0)] == [event.seq]
