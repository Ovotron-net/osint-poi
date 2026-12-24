"""Apache AGE session helpers."""

from typing import Any

import psycopg

GRAPH_NAME = "osint"
"""The platform's AGE graph, created by the first migration."""


def prepare_age_session(conn: psycopg.Connection[Any]) -> None:
    """Make ``cypher()`` callable on this connection.

    ``LOAD 'age'`` needs superuser unless the library is preloaded or installed
    under ``$libdir/plugins``; the production deployment epic must set that up
    for the non-superuser application role.
    """
    conn.execute("LOAD 'age'")
    conn.execute('SET search_path = ag_catalog, "$user", public')
