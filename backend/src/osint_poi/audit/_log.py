"""Writing and reading append-only audit events (SEC-05)."""

import ipaddress
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

import anyio.to_thread
import psycopg
from psycopg.rows import dict_row


class AuditAction(StrEnum):
    """What was done. One member per audited action, so the vocabulary is reviewable."""

    SYSTEM_PING = "system.ping"
    AUDIT_READ = "audit.read"
    """Someone read the audit log; details hold the filters they used."""


@dataclass(frozen=True)
class AuditEvent:
    seq: int
    """Increasing in commit order, with possible gaps."""
    occurred_at: datetime
    """Set by the database, never by the caller."""
    actor_id: str
    action: str
    case_id: uuid.UUID | None
    ip_address: str | None
    details: Mapping[str, object] = field(default_factory=dict)


MAX_PAGE_SIZE = 200


@dataclass(frozen=True)
class AuditQuery:
    """Which events to read: every filter given must match. Newest first."""

    actor_id: str | None = None
    case_id: uuid.UUID | None = None
    action: str | None = None
    occurred_from: datetime | None = None
    """Inclusive."""
    occurred_to: datetime | None = None
    """Exclusive."""
    before_seq: int | None = None
    """Only events older than this; the previous page's `next_before_seq`."""
    limit: int = 50

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= MAX_PAGE_SIZE:
            raise ValueError(f"limit must be between 1 and {MAX_PAGE_SIZE}")


@dataclass(frozen=True)
class AuditPage:
    events: list[AuditEvent]
    next_before_seq: int | None
    """Pass as `before_seq` for the next, older page; None on the last page."""


class AuditWriteError(RuntimeError):
    """The event could not be recorded. Callers must not carry on with the action."""


class AuditReadError(RuntimeError):
    """The log could not be read."""


_INSERT = """
    INSERT INTO public.audit_events (actor_id, case_id, action, ip_address, details)
    VALUES (%(actor_id)s, %(case_id)s, %(action)s, %(ip_address)s, %(details)s)
    RETURNING seq, occurred_at, actor_id, case_id, action, host(ip_address) AS ip_address, details
"""

# Local to the transaction. Includes time spent waiting for locks.
_SET_TIMEOUT = "SELECT set_config('statement_timeout', %(timeout)s, true)"

_SELECT_AFTER = """
    SELECT seq, occurred_at, actor_id, case_id, action, host(ip_address) AS ip_address, details
    FROM public.audit_events WHERE seq > %(after)s ORDER BY seq LIMIT %(limit)s
"""


_COLUMNS = "seq, occurred_at, actor_id, case_id, action, host(ip_address) AS ip_address, details"

# Each filter is a fixed fragment; only values travel as parameters.
_FILTERS = {
    "actor_id": "actor_id = %(actor_id)s",
    "case_id": "case_id = %(case_id)s",
    "action": "action = %(action)s",
    "occurred_from": "occurred_at >= %(occurred_from)s",
    "occurred_to": "occurred_at < %(occurred_to)s",
    "before_seq": "seq < %(before_seq)s",
}


def _search_sql(query: AuditQuery) -> tuple[str, dict[str, object]]:
    params: dict[str, object] = {
        name: getattr(query, name) for name in _FILTERS if getattr(query, name) is not None
    }
    where = " AND ".join(_FILTERS[name] for name in params) or "TRUE"
    # One row more than the page, to know whether an older page exists.
    params["limit"] = query.limit + 1
    sql = (
        f"SELECT {_COLUMNS} FROM public.audit_events"  # noqa: S608 - fixed fragments only
        f" WHERE {where} ORDER BY seq DESC LIMIT %(limit)s"
    )
    return sql, params


class AuditLog:
    """The append-only audit log in Postgres.

    Record an event before carrying out the action it describes: if recording
    fails, AuditWriteError is raised and the action must not happen.

    Auditors read every event (SEC-01), so `details` must not carry case
    intelligence such as selector values or results: refer to them by ID.
    """

    def __init__(
        self,
        database_url: str,
        *,
        connect_timeout_seconds: int = 5,
        write_timeout_seconds: float = 5.0,
    ) -> None:
        self._database_url = database_url
        self._connect_timeout = connect_timeout_seconds
        self._write_timeout_ms = max(1, int(write_timeout_seconds * 1000))

    async def record(
        self,
        *,
        actor_id: str,
        action: AuditAction,
        ip_address: str | None,
        case_id: uuid.UUID | None = None,
        details: Mapping[str, object] | None = None,
    ) -> AuditEvent:
        params = {
            "actor_id": actor_id,
            "case_id": case_id,
            "action": action.value,
            "ip_address": _valid_ip_or_none(ip_address),
            "details": json.dumps(dict(details or {})),
        }
        # Sync driver in a thread: psycopg's async mode needs a selector event
        # loop, which uvicorn does not use on Windows.
        try:
            row = await anyio.to_thread.run_sync(self._insert, params)
        except psycopg.Error as exc:
            raise AuditWriteError(f"could not record audit event {action.value}") from exc
        return _event(row)

    async def read_after(self, seq: int, *, limit: int = 100) -> list[AuditEvent]:
        """Events with a sequence number above `seq`, oldest first."""
        rows = await anyio.to_thread.run_sync(self._select_after, seq, limit)
        return [_event(row) for row in rows]

    async def search(self, query: AuditQuery) -> AuditPage:
        """One page of events matching `query`, newest first."""
        sql, params = _search_sql(query)
        try:
            rows = await anyio.to_thread.run_sync(self._select, sql, params)
        except psycopg.Error as exc:
            raise AuditReadError("could not read the audit log") from exc
        events = [_event(row) for row in rows[: query.limit]]
        has_older = len(rows) > query.limit
        return AuditPage(events=events, next_before_seq=events[-1].seq if has_older else None)

    def _connect(self) -> psycopg.Connection[dict[str, object]]:
        return psycopg.connect(
            self._database_url, connect_timeout=self._connect_timeout, row_factory=dict_row
        )

    def _insert(self, params: Mapping[str, object]) -> dict[str, object]:
        with self._connect() as conn:
            # Inserts queue on the ordering lock (migration 0002). Give up rather
            # than wait for ever behind a stuck writer, so the caller fails closed.
            conn.execute(_SET_TIMEOUT, {"timeout": f"{self._write_timeout_ms}ms"})
            row = conn.execute(_INSERT, params).fetchone()
        if row is None:  # pragma: no cover - INSERT ... RETURNING always returns a row
            raise AuditWriteError("insert returned no row")
        return row

    def _select_after(self, seq: int, limit: int) -> list[dict[str, object]]:
        return self._select(_SELECT_AFTER, {"after": seq, "limit": limit})

    def _select(self, sql: str, params: Mapping[str, object]) -> list[dict[str, object]]:
        with self._connect() as conn:
            return conn.execute(sql, params).fetchall()


def _valid_ip_or_none(value: str | None) -> str | None:
    """Keep the event even when the peer address is not an IP (e.g. a test client)."""
    if value is None:
        return None
    try:
        # A link-local IPv6 peer may carry a zone (fe80::1%eth0), which only
        # means something on this host and which Postgres inet refuses.
        return str(ipaddress.ip_address(value.partition("%")[0]))
    except ValueError:
        return None


def _event(row: Mapping[str, object]) -> AuditEvent:
    details = row["details"]
    seq = row["seq"]
    occurred_at = row["occurred_at"]
    case_id = row["case_id"]
    ip_address = row["ip_address"]
    if not (
        isinstance(seq, int)
        and isinstance(occurred_at, datetime)
        and isinstance(details, dict)
        and (case_id is None or isinstance(case_id, uuid.UUID))
        and (ip_address is None or isinstance(ip_address, str))
    ):  # pragma: no cover - guarded by the table's column types
        raise TypeError(f"unexpected audit row shape: {row!r}")
    return AuditEvent(
        seq=seq,
        occurred_at=occurred_at,
        actor_id=str(row["actor_id"]),
        action=str(row["action"]),
        case_id=case_id,
        ip_address=ip_address,
        details=details,
    )
