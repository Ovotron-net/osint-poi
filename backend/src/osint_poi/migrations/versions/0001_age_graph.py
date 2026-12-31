"""Enable Apache AGE and create the platform graph (ADR-0002).

Revision ID: 0001_age_graph
Revises:
Create Date: 2026-12-24
"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from alembic import op

revision: str = "0001_age_graph"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


@contextmanager
def _age_search_path() -> Iterator[None]:
    """AGE's graph functions resolve its operator classes via search_path.

    The incoming path is put back afterwards: Alembic finds its unqualified
    version table through it. It is parked in a transaction-local setting
    rather than read into Python, so offline (--sql) migrations work too.
    """
    op.execute(
        "SELECT set_config('osint_migration.search_path', current_setting('search_path'), true)"
    )
    op.execute('SET LOCAL search_path = ag_catalog, "$user", public')
    yield
    op.execute(
        "SELECT set_config('search_path', current_setting('osint_migration.search_path'), true)"
    )


# Frozen here on purpose: migrations must not change if app constants do.
GRAPH = "osint"


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS age")
    with _age_search_path():
        op.execute(f"SELECT ag_catalog.create_graph('{GRAPH}')")


def downgrade() -> None:
    with _age_search_path():
        op.execute(f"SELECT ag_catalog.drop_graph('{GRAPH}', true)")
    op.execute("DROP EXTENSION IF EXISTS age")
