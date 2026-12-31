from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from receipts.config import Settings
from receipts.models import Base, Task
from receipts.tasks import use_task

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
        settings.model_copy(update={"db_name": "postgres"}).owner_database_url,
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
    """A migrated database with no rows in it, connected as the owner."""
    engine = create_engine(database.owner_database_url)
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield engine
    engine.dispose()


@pytest.fixture
def app_engine(database: Settings, engine: Engine) -> Iterator[Engine]:
    """The same empty database, connected as the limited login the API uses."""
    app_engine = create_engine(database.database_url)
    yield app_engine
    app_engine.dispose()


@pytest.fixture
def task_id(engine: Engine) -> int:
    with Session(engine) as session, session.begin():
        task = Task(summary="Test task")
        session.add(task)
        session.flush()
        return task.id


@pytest.fixture
def in_task(engine: Engine, task_id: int):
    """Open a transaction whose changes belong to the test task."""

    @contextmanager
    def transaction() -> Iterator[Session]:
        with Session(engine) as session, session.begin():
            use_task(session, task_id)
            yield session

    return transaction
