"""Delivery cursors for forwarding audit events to a SIEM (SEC-05).

The audit table is the outbox. For each sink, the relay remembers the highest
`seq` the sink has accepted; it reads events after it, delivers them and
advances the cursor in the same transaction, so a failed delivery is retried
and nothing is skipped (at-least-once). The relay locks the sink's row while
it works, so concurrent relays take turns instead of delivering twice.

A cursor only moves forward: replaying history to a sink is an operator's
decision, made as the table owner.

Revision ID: 0003_audit_delivery_cursors
Revises: 0002_audit_events
Create Date: 2026-12-25
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_audit_delivery_cursors"
down_revision: str | None = "0002_audit_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here on purpose: migrations must not change if app constants do.
APP_ROLE = "osint_app"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE public.audit_delivery_cursors (
            sink text PRIMARY KEY CHECK (sink <> ''),
            last_seq bigint NOT NULL DEFAULT 0 CHECK (last_seq >= 0),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.audit_delivery_cursors_forward_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.last_seq < OLD.last_seq THEN
                RAISE EXCEPTION 'delivery cursor for % cannot move back from % to %',
                    OLD.sink, OLD.last_seq, NEW.last_seq
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_delivery_cursors_forward_only BEFORE UPDATE"
        " ON public.audit_delivery_cursors FOR EACH ROW"
        " EXECUTE FUNCTION public.audit_delivery_cursors_forward_only()"
    )
    op.execute("REVOKE ALL ON public.audit_delivery_cursors FROM PUBLIC")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON public.audit_delivery_cursors TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE public.audit_delivery_cursors")
    op.execute("DROP FUNCTION public.audit_delivery_cursors_forward_only()")
