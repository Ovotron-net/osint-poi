import uuid
from collections.abc import Iterator

import psycopg
import pytest
from sqlalchemy.engine import make_url

from osint_poi.settings import Settings


@pytest.fixture
def scratch_database_url() -> Iterator[str]:
    """A throwaway Postgres database on the compose server, dropped afterwards.

    Migration tests (including downgrades) run here so they never touch the dev data.
    """
    admin_url = Settings().migrations_database_url.get_secret_value()
    name = f"osint_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    try:
        yield make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
