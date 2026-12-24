"""Append-only audit log (SEC-05).

Security-relevant actions record an AuditEvent before they happen. The table
rejects UPDATE, DELETE and TRUNCATE at the database, and the application's
database role may only insert and read events.
"""

from osint_poi.audit._log import AuditAction, AuditEvent, AuditLog, AuditWriteError

__all__ = ["AuditAction", "AuditEvent", "AuditLog", "AuditWriteError"]
