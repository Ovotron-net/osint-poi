"""Alembic migrations and the AGE graph, against a scratch database (ADR-0002)."""

import uuid

import psycopg
import pytest

from osint_poi.graph.age import GRAPH_NAME, prepare_age_session
from osint_poi.migrations_runner import downgrade_to_base, upgrade_to_head

pytestmark = pytest.mark.integration


def test_upgrade_creates_age_extension_and_platform_graph(scratch_database_url: str) -> None:
    upgrade_to_head(scratch_database_url)

    with psycopg.connect(scratch_database_url) as conn:
        assert conn.execute("SELECT 1 FROM pg_extension WHERE extname = 'age'").fetchone()
        graph = conn.execute(
            "SELECT 1 FROM ag_catalog.ag_graph WHERE name = %s", (GRAPH_NAME,)
        ).fetchone()
        assert graph


def test_node_written_through_cypher_reads_back(scratch_database_url: str) -> None:
    upgrade_to_head(scratch_database_url)
    probe_id = uuid.uuid4().hex

    with psycopg.connect(scratch_database_url) as conn:
        prepare_age_session(conn)
        conn.execute(
            # Constant graph name and a generated hex id only, so no injection risk here;
            # real graph writes must use AGE's parameterized cypher (graph pipeline epic).
            f"SELECT * FROM cypher('{GRAPH_NAME}', $$ "  # noqa: S608
            f"CREATE (:Probe {{probe_id: '{probe_id}'}}) $$) AS (v agtype)"
        )
        row = conn.execute(
            f"SELECT * FROM cypher('{GRAPH_NAME}', $$ "  # noqa: S608
            f"MATCH (p:Probe {{probe_id: '{probe_id}'}}) RETURN p.probe_id $$) AS (id agtype)"
        ).fetchone()

    assert row is not None
    assert row[0] == f'"{probe_id}"'  # agtype renders strings as JSON


def test_downgrade_removes_graph_and_extension_cleanly(scratch_database_url: str) -> None:
    upgrade_to_head(scratch_database_url)

    downgrade_to_base(scratch_database_url)

    with psycopg.connect(scratch_database_url) as conn:
        assert conn.execute("SELECT 1 FROM pg_extension WHERE extname = 'age'").fetchone() is None
    upgrade_to_head(scratch_database_url)  # and the migration is re-runnable afterwards
