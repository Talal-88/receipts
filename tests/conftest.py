from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text

from receipts.config import Settings
from receipts.models import Base

ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"


@pytest.fixture(scope="session")
def settings() -> Settings:
    """Point everything at a throwaway database, never the one you develop with."""
    return Settings(db_name="receipts_test")


@pytest.fixture(scope="session")
def alembic_config(settings: Settings) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.attributes["settings"] = settings
    return config


@pytest.fixture(scope="session")
def database(settings: Settings, alembic_config: Config) -> Settings:
    """Rebuild the test database once per run and migrate it."""
    server = create_engine(
        settings.model_copy(update={"db_name": "postgres"}).database_url,
        isolation_level="AUTOCOMMIT",
    )
    with server.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {settings.db_name} WITH (FORCE)"))
        connection.execute(text(f"CREATE DATABASE {settings.db_name}"))
    server.dispose()
    command.upgrade(alembic_config, "head")
    return settings


@pytest.fixture
def engine(database: Settings) -> Iterator[Engine]:
    """A migrated database with no rows in it."""
    engine = create_engine(database.database_url)
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield engine
    engine.dispose()
