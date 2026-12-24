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
    """AGE's graph functions resolve its operator classes via search_path."""
    op.execute('SET LOCAL search_path = ag_catalog, "$user", public')
    yield
    op.execute('SET LOCAL search_path = "$user", public')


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
