"""An in-memory stand-in for the audit log in unit tests."""

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime

from osint_poi.audit import (
    AuditAction,
    AuditEvent,
    AuditLog,
    AuditPage,
    AuditQuery,
    AuditReadError,
    AuditWriteError,
)


class RecordingAuditLog(AuditLog):
    """Keeps events in a list; set `fail` (writes) or `fail_reads` to simulate an outage.

    `queries` holds every search, so tests can check what the API asked for.
    """

    def __init__(self, *, fail: bool = False, fail_reads: bool = False) -> None:
        super().__init__("postgresql://unused")
        self.events: list[AuditEvent] = []
        self.queries: list[AuditQuery] = []
        self.fail = fail
        self.fail_reads = fail_reads

    async def record(
        self,
        *,
        actor_id: str,
        action: AuditAction,
        ip_address: str | None,
        case_id: uuid.UUID | None = None,
        details: Mapping[str, object] | None = None,
    ) -> AuditEvent:
        if self.fail:
            raise AuditWriteError("simulated outage")
        event = AuditEvent(
            seq=len(self.events) + 1,
            occurred_at=datetime.now(UTC),
            actor_id=actor_id,
            action=action.value,
            case_id=case_id,
            ip_address=ip_address,
            details=dict(details or {}),
        )
        self.events.append(event)
        return event

    async def search(self, query: AuditQuery) -> AuditPage:
        self.queries.append(query)
        if self.fail_reads:
            raise AuditReadError("simulated outage")
        matching = [
            e
            for e in reversed(self.events)
            if (query.actor_id is None or e.actor_id == query.actor_id)
            and (query.case_id is None or e.case_id == query.case_id)
            and (query.action is None or e.action == query.action)
            and (query.before_seq is None or e.seq < query.before_seq)
        ]
        page = matching[: query.limit]
        more = len(matching) > query.limit
        return AuditPage(events=page, next_before_seq=page[-1].seq if more else None)
