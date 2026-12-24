"""Run Alembic migrations programmatically (used by tests and tooling)."""

from alembic import command
from alembic.config import Config


def _config(database_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", "osint_poi:migrations")
    # Passed as an attribute, not a main option: configparser would treat
    # any '%' in the password as interpolation syntax.
    config.attributes["database_url"] = database_url
    return config


def upgrade_to_head(database_url: str) -> None:
    command.upgrade(_config(database_url), "head")


def downgrade_to_base(database_url: str) -> None:
    command.downgrade(_config(database_url), "base")
