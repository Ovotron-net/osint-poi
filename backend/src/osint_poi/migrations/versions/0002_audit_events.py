"""Append-only audit log and the application's least-privilege role (SEC-05).

The application connects as a login that is a member of `osint_app`, which may
only INSERT and SELECT audit events, and may insert only the caller-supplied
columns: `seq` and `occurred_at` are always set by the database. Triggers
reject UPDATE, DELETE and TRUNCATE for every role, the table owner included.

Every name is schema-qualified: the dev owner login is called `osint`, the
same as the AGE graph's schema, so an unqualified name would follow
search_path ("$user", public) into the graph schema.

A superuser can still bypass triggers (session_replication_role, ALTER TABLE
... DISABLE TRIGGER); forwarding events to an external SIEM (#41) is what
makes tampering at that level detectable.

Revision ID: 0002_audit_events
Revises: 0001_age_graph
Create Date: 2026-12-24
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_audit_events"
down_revision: str | None = "0001_age_graph"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here on purpose: migrations must not change if app constants do.
APP_ROLE = "osint_app"
# Arbitrary constant key for the advisory lock that serialises inserts.
ORDERING_LOCK_KEY = 0x05A0D17


def upgrade() -> None:
    # Roles are cluster-wide, so another database on the server may have
    # created it already. NOLOGIN: deployments add a login with IN ROLE.
    op.execute(
        f"""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                CREATE ROLE {APP_ROLE} NOLOGIN;
            END IF;
        END $$
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")

    op.execute(
        """
        CREATE TABLE public.audit_events (
            seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            actor_id text NOT NULL CHECK (actor_id <> ''),
            case_id uuid,
            action text NOT NULL CHECK (action <> ''),
            ip_address inet,
            details jsonb NOT NULL DEFAULT '{}'::jsonb
                CHECK (jsonb_typeof(details) = 'object')
        )
        """
    )
    op.execute("CREATE INDEX audit_events_case_id ON public.audit_events (case_id, seq)")
    op.execute("CREATE INDEX audit_events_actor_id ON public.audit_events (actor_id, seq)")

    op.execute(
        """
        CREATE FUNCTION public.audit_events_reject_change() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit events are append-only: % is not allowed', TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_events_no_update_delete BEFORE UPDATE OR DELETE"
        " ON public.audit_events FOR EACH ROW EXECUTE FUNCTION public.audit_events_reject_change()"
    )
    op.execute(
        "CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE"
        " ON public.audit_events FOR EACH STATEMENT"
        " EXECUTE FUNCTION public.audit_events_reject_change()"
    )

    # Statement-level BEFORE triggers run before row defaults, so `seq` is
    # drawn under this lock and commit order matches `seq` order. A relay that
    # reads "after the last seq delivered" (#41) can then never skip an event
    # that committed late with a lower number.
    op.execute(
        f"""
        CREATE FUNCTION public.audit_events_serialise_inserts() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM pg_advisory_xact_lock({ORDERING_LOCK_KEY});
            RETURN NULL;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_events_serialise BEFORE INSERT ON public.audit_events"
        " FOR EACH STATEMENT EXECUTE FUNCTION public.audit_events_serialise_inserts()"
    )

    op.execute("REVOKE ALL ON public.audit_events FROM PUBLIC")
    op.execute(f"GRANT SELECT ON public.audit_events TO {APP_ROLE}")
    op.execute(
        f"GRANT INSERT (actor_id, case_id, action, ip_address, details)"
        f" ON public.audit_events TO {APP_ROLE}"
    )


def downgrade() -> None:
    # The role is left in place: it is cluster-wide and may hold grants in
    # other databases on the same server.
    op.execute("DROP TABLE public.audit_events")
    op.execute("DROP FUNCTION public.audit_events_serialise_inserts()")
    op.execute("DROP FUNCTION public.audit_events_reject_change()")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {APP_ROLE}")
