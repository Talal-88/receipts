import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import anthropic
import httpx2
import pytest
from alembic import command
from alembic.config import Config
from fake_claude import FakeClaude
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.orm import Session

from receipts.agents.claude import Claude
from receipts.app import create_app
from receipts.config import Settings
from receipts.models import Refund, Task
from receipts.seed import reset, seed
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


@pytest.fixture(scope="session")
def owner_pool(database: Settings) -> Iterator[Engine]:
    """Opening a connection is the slowest part of a test, so the tests share them."""
    engine = create_engine(database.owner_database_url)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_pool(database: Settings) -> Iterator[Engine]:
    engine = create_engine(database.database_url)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def verifier_pool(database: Settings) -> Iterator[Engine]:
    engine = create_engine(database.verifier_database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def engine(owner_pool: Engine) -> Engine:
    """A migrated database with no rows in it, connected as the owner."""
    reset(owner_pool)
    return owner_pool


@pytest.fixture
def app_engine(engine: Engine, app_pool: Engine) -> Engine:
    """The same database, connected as the limited login the API uses."""
    return app_pool


@pytest.fixture
def verifier_engine(engine: Engine, verifier_pool: Engine) -> Engine:
    """The same database, connected as the login that closes tasks and writes receipts."""
    return verifier_pool


@pytest.fixture
def shop(engine: Engine) -> Engine:
    """The sample shop, connected as the owner."""
    seed(engine)
    return engine


@pytest.fixture
def refunds(shop: Engine) -> Callable[[], list[tuple[int, int, str]]]:
    """The refunds that are in the database now, without the two from the sample shop."""

    def read() -> list[tuple[int, int, str]]:
        with Session(shop) as session:
            rows = session.execute(
                select(Refund.order_id, Refund.amount_baisa, Refund.reason)
                .where(Refund.id > 2)
                .order_by(Refund.id)
            )
            return [tuple(row) for row in rows]

    return read


@pytest.fixture
def client(shop: Engine, database: Settings) -> Iterator[TestClient]:
    """The API, with the sample shop behind it."""
    with TestClient(create_app(database), base_url="http://localhost") as client:
        yield client


@pytest.fixture
def fake() -> Iterator[FakeClaude]:
    """What Claude will answer is written by the test, and has to be used up by it."""
    fake = FakeClaude()
    yield fake
    assert fake.surprises == 0, "Claude was asked more often than planned"
    assert fake.script == [], "Claude was asked less often than planned"


@pytest.fixture
def claude(fake: FakeClaude) -> Claude:
    client = anthropic.Anthropic(
        api_key="not-a-key",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(fake)),
    )
    return Claude(client, "claude-haiku-5-5")


@pytest.fixture
def task_id(request: pytest.FixtureRequest, engine: Engine) -> int:
    """An open task, so changes can be made."""
    if "shop" in request.fixturenames:  # loading the shop is a task too, and only one is open
        request.getfixturevalue("shop")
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


@pytest.fixture
def wait_until_blocked(engine: Engine) -> Callable[[], None]:
    """Wait until another connection is stuck behind a lock, instead of guessing with a sleep."""
    blocked = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )

    def wait() -> None:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with engine.connect() as connection:
                if connection.scalar(blocked):
                    return
            time.sleep(0.02)
        pytest.fail("nothing was waiting for a lock")

    return wait
