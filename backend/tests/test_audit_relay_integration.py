"""Forwarding audit events to a sink, against real Postgres (#41, SEC-05)."""

import threading
import time
from collections.abc import Iterator, Sequence

import psycopg
import pytest

from osint_poi.audit import AuditAction, AuditEvent, AuditLog, AuditRelay, SinkError

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class ListSink:
    """Accepts events into a list; set `fail` to refuse the next deliveries."""

    def __init__(self, name: str = "test-sink") -> None:
        self.name = name
        self.batches: list[list[int]] = []
        self.fail = False

    def deliver(self, events: Sequence[AuditEvent]) -> None:
        if self.fail:
            raise SinkError("sink is down")
        self.batches.append([event.seq for event in events])

    @property
    def delivered(self) -> list[int]:
        return [seq for batch in self.batches for seq in batch]


class GatedSink(ListSink):
    """Blocks inside deliver() until released, to hold a relay mid-delivery."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def deliver(self, events: Sequence[AuditEvent]) -> None:
        self.entered.set()
        assert self.release.wait(timeout=10)
        super().deliver(events)


async def _record(audit: AuditLog, count: int) -> list[int]:
    return [
        (await audit.record(actor_id="alice", action=AuditAction.SYSTEM_PING, ip_address=None)).seq
        for _ in range(count)
    ]


def _cursor(migrated_url: str, sink: str) -> int | None:
    with psycopg.connect(migrated_url) as conn:
        row = conn.execute(
            "SELECT last_seq FROM public.audit_delivery_cursors WHERE sink = %s", (sink,)
        ).fetchone()
    return None if row is None else int(row[0])


async def test_delivers_new_events_in_order_and_advances_the_cursor(
    app_url: str, migrated_url: str
) -> None:
    seqs = await _record(AuditLog(app_url), 3)
    sink = ListSink()
    relay = AuditRelay(app_url, sink)

    assert relay.deliver_batch() == 3
    assert relay.deliver_batch() == 0

    assert sink.batches == [seqs]
    assert _cursor(migrated_url, "test-sink") == seqs[-1]


async def test_delivers_in_batches_until_drained(app_url: str) -> None:
    seqs = await _record(AuditLog(app_url), 5)
    sink = ListSink()
    relay = AuditRelay(app_url, sink, batch_size=2)

    counts = [relay.deliver_batch() for _ in range(4)]

    assert counts == [2, 2, 1, 0]
    assert sink.batches == [seqs[0:2], seqs[2:4], seqs[4:]]


async def test_a_refused_delivery_keeps_the_cursor_and_is_retried(
    app_url: str, migrated_url: str
) -> None:
    audit = AuditLog(app_url)
    first = await _record(audit, 2)
    sink = ListSink()
    relay = AuditRelay(app_url, sink)
    relay.deliver_batch()
    later = await _record(audit, 2)

    sink.fail = True
    with pytest.raises(SinkError):
        relay.deliver_batch()
    assert _cursor(migrated_url, "test-sink") == first[-1]

    sink.fail = False
    assert relay.deliver_batch() == 2
    assert sink.batches == [first, later]
    assert _cursor(migrated_url, "test-sink") == later[-1]


async def test_a_restarted_relay_resumes_from_the_cursor(app_url: str) -> None:
    audit = AuditLog(app_url)
    first = await _record(audit, 2)
    AuditRelay(app_url, ListSink()).deliver_batch()
    later = await _record(audit, 1)

    sink = ListSink()
    AuditRelay(app_url, sink).deliver_batch()  # a new process, same sink name

    assert sink.delivered == later
    assert first[-1] < later[0]


async def test_each_sink_has_its_own_cursor(app_url: str) -> None:
    seqs = await _record(AuditLog(app_url), 2)
    log_sink, webhook_sink = ListSink("json-log"), ListSink("webhook")

    AuditRelay(app_url, log_sink).deliver_batch()
    AuditRelay(app_url, webhook_sink).deliver_batch()

    assert log_sink.delivered == seqs
    assert webhook_sink.delivered == seqs


async def test_concurrent_relays_take_turns_and_deliver_once(app_url: str) -> None:
    seqs = await _record(AuditLog(app_url), 3)
    gated = GatedSink()
    other = ListSink()  # same name: another replica of the same relay
    first = threading.Thread(target=AuditRelay(app_url, gated).deliver_batch)
    first.start()
    assert gated.entered.wait(timeout=10)

    second_result: list[int] = []
    second = threading.Thread(
        target=lambda: second_result.append(AuditRelay(app_url, other).deliver_batch())
    )
    second.start()
    second.join(timeout=1)
    assert second.is_alive(), "the second relay did not wait for the first"

    gated.release.set()
    first.join(timeout=10)
    second.join(timeout=10)

    assert gated.delivered == seqs
    assert other.delivered == []
    assert second_result == [0]


async def test_recording_events_never_waits_for_a_delivery(app_url: str) -> None:
    audit = AuditLog(app_url)
    await _record(audit, 1)
    gated = GatedSink()
    relay = threading.Thread(target=AuditRelay(app_url, gated).deliver_batch)
    relay.start()
    assert gated.entered.wait(timeout=10)
    try:
        started = time.monotonic()
        await _record(audit, 1)
        assert time.monotonic() - started < 2
    finally:
        gated.release.set()
        relay.join(timeout=10)


@pytest.fixture
def as_app_role(migrated_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated_url, autocommit=True) as conn:
        conn.execute("SET ROLE osint_app")
        yield conn


def test_a_cursor_never_moves_back(as_app_role: psycopg.Connection) -> None:
    as_app_role.execute(
        "INSERT INTO public.audit_delivery_cursors (sink, last_seq) VALUES ('s', 10)"
    )

    with pytest.raises(psycopg.errors.CheckViolation, match="cannot move back"):
        as_app_role.execute("UPDATE public.audit_delivery_cursors SET last_seq = 9")


def test_the_app_cannot_delete_a_cursor(as_app_role: psycopg.Connection) -> None:
    as_app_role.execute("INSERT INTO public.audit_delivery_cursors (sink) VALUES ('s')")

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_app_role.execute("DELETE FROM public.audit_delivery_cursors")


def test_a_relay_raises_when_the_database_is_unreachable() -> None:
    relay = AuditRelay(
        "postgresql://nobody:x@127.0.0.1:1/none", ListSink(), connect_timeout_seconds=1
    )

    with pytest.raises(psycopg.OperationalError):
        relay.deliver_batch()
