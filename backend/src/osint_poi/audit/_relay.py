"""The outbox relay: forwards audit events to a sink after a stored cursor (SEC-05).

Each batch runs in one transaction: lock the sink's cursor row, read the events
after it in `seq` order, hand them to the sink, move the cursor to the last one.
If the sink refuses, the transaction rolls back and the same events are offered
next time, so delivery is at-least-once and in order. The row lock makes a
second relay for the same sink wait its turn rather than deliver twice, and it
never blocks recording events: inserts take a different lock.

Because inserts draw `seq` under a lock held to commit (migration 0002), an
event with a lower `seq` can never commit after the cursor has passed it.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import NoReturn

import anyio.to_thread
import psycopg
from psycopg.rows import dict_row

from osint_poi.audit._log import _event
from osint_poi.audit._sinks import AuditSink, SinkError

logger = logging.getLogger(__name__)

_ENSURE_CURSOR = """
    INSERT INTO public.audit_delivery_cursors (sink) VALUES (%(sink)s) ON CONFLICT DO NOTHING
"""
_LOCK_CURSOR = """
    SELECT last_seq FROM public.audit_delivery_cursors WHERE sink = %(sink)s FOR UPDATE
"""
_NEXT_EVENTS = """
    SELECT seq, occurred_at, actor_id, case_id, action, host(ip_address) AS ip_address, details
    FROM public.audit_events WHERE seq > %(after)s ORDER BY seq LIMIT %(limit)s
"""
_ADVANCE_CURSOR = """
    UPDATE public.audit_delivery_cursors SET last_seq = %(seq)s, updated_at = clock_timestamp()
    WHERE sink = %(sink)s
"""


class AuditRelay:
    def __init__(
        self,
        database_url: str,
        sink: AuditSink,
        *,
        batch_size: int = 100,
        interval_seconds: float = 1.0,
        max_backoff_seconds: float = 60.0,
        connect_timeout_seconds: int = 5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        self._database_url = database_url
        self._sink = sink
        self._batch_size = batch_size
        self._interval = interval_seconds
        self._max_backoff = max_backoff_seconds
        self._connect_timeout = connect_timeout_seconds
        self._sleep = sleep

    def deliver_batch(self) -> int:
        """Forward the next batch; returns how many events the sink accepted.

        Raises SinkError if the sink refused (nothing is marked delivered) and
        psycopg errors if the database is unavailable. Blocking: run it in a
        worker thread from async code.
        """
        sink = {"sink": self._sink.name}
        with psycopg.connect(
            self._database_url, connect_timeout=self._connect_timeout, row_factory=dict_row
        ) as conn:
            conn.execute(_ENSURE_CURSOR, sink)
            cursor = conn.execute(_LOCK_CURSOR, sink).fetchone()
            if cursor is None:  # pragma: no cover - the row was just ensured
                raise RuntimeError("delivery cursor row missing")
            rows = conn.execute(
                _NEXT_EVENTS, {"after": cursor["last_seq"], "limit": self._batch_size}
            ).fetchall()
            if not rows:
                return 0
            events = [_event(row) for row in rows]
            self._sink.deliver(events)
            conn.execute(_ADVANCE_CURSOR, {**sink, "seq": events[-1].seq})
        return len(events)

    async def run_forever(self) -> NoReturn:
        """Deliver until cancelled. Failures are logged and retried with backoff.

        Runs beside request handling, never in it: a sink outage delays
        delivery but never blocks or fails a request.
        """
        failures = 0
        delay = 0.0
        while True:
            try:
                delivered = await anyio.to_thread.run_sync(self.deliver_batch)
            except Exception as exc:
                failures += 1
                # Only SinkError promises a message free of secrets: libpq quotes a
                # malformed connection string, password included (SEC-04).
                reason = str(exc) if isinstance(exc, SinkError) else type(exc).__name__
                logger.warning("audit delivery to %s failed: %s", self._sink.name, reason)
                delay = (
                    min(self._interval, self._max_backoff)
                    if failures == 1
                    else min(delay * 2, self._max_backoff)
                )
                await self._sleep(delay)
                continue
            if failures:
                logger.info("audit delivery to %s resumed", self._sink.name)
                failures = 0
            if delivered < self._batch_size:
                await self._sleep(self._interval)
