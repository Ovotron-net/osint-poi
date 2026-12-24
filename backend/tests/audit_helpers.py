"""An in-memory stand-in for the audit log in unit tests."""

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime

from osint_poi.audit import AuditAction, AuditEvent, AuditLog, AuditWriteError


class RecordingAuditLog(AuditLog):
    """Keeps events in a list; set `fail` to simulate the database being down."""

    def __init__(self, *, fail: bool = False) -> None:
        super().__init__("postgresql://unused")
        self.events: list[AuditEvent] = []
        self.fail = fail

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
