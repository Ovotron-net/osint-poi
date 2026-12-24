"""The audit log against real Postgres: append-only for every role (SEC-05)."""

import threading
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from sqlalchemy.engine import make_url

from osint_poi.audit import AuditAction, AuditLog, AuditWriteError
from osint_poi.migrations_runner import upgrade_to_head
from osint_poi.settings import Settings

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

APP_ROLE = "osint_app"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def migrated_url(scratch_database_url: str) -> str:
    upgrade_to_head(scratch_database_url)
    return scratch_database_url


@pytest.fixture
def app_url(migrated_url: str) -> str:
    """The scratch database, reached with the application's own login."""
    app = make_url(Settings().database_url.get_secret_value())
    return (
        make_url(migrated_url)
        .set(username=app.username, password=app.password)
        .render_as_string(hide_password=False)
    )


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


async def test_record_keeps_the_event_when_the_peer_is_not_an_ip(app_url: str) -> None:
    event = await AuditLog(app_url).record(
        actor_id="s", action=AuditAction.SYSTEM_PING, ip_address="testclient"
    )

    assert event.ip_address is None


async def test_record_raises_when_the_database_is_unreachable() -> None:
    audit = AuditLog("postgresql://nobody:x@127.0.0.1:1/none", connect_timeout_seconds=1)

    with pytest.raises(AuditWriteError):
        await audit.record(actor_id="s", action=AuditAction.SYSTEM_PING, ip_address=None)
