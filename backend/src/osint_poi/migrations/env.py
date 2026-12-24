"""Alembic environment: one Postgres database, migrated online."""

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.engine import make_url

from osint_poi.settings import Settings

config = context.config
database_url: str = (
    config.attributes.get("database_url") or Settings().migrations_database_url.get_secret_value()
)
# Use the psycopg 3 driver (already a dependency) rather than psycopg2.
url = make_url(database_url).set(drivername="postgresql+psycopg")

if context.is_offline_mode():
    context.configure(url=url, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
