"""Append-only audit log (SEC-05).

Security-relevant actions record an AuditEvent before they happen. The table
rejects UPDATE, DELETE and TRUNCATE at the database, and the application's
database role may only insert and read events. Auditors search the log
through AuditLog.search; reading it is itself audited (AuditAction.AUDIT_READ).
"""

from osint_poi.audit._log import (
    MAX_PAGE_SIZE,
    AuditAction,
    AuditEvent,
    AuditLog,
    AuditPage,
    AuditQuery,
    AuditReadError,
    AuditWriteError,
)

__all__ = [
    "MAX_PAGE_SIZE",
    "AuditAction",
    "AuditEvent",
    "AuditLog",
    "AuditPage",
    "AuditQuery",
    "AuditReadError",
    "AuditWriteError",
]
