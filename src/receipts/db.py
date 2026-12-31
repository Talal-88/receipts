import logging

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from receipts.config import Settings

log = logging.getLogger(__name__)


def make_engine(settings: Settings) -> Engine:
    """Set up the connection pool. Nothing connects until the first query."""
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2},
    )


def database_is_up(engine: Engine) -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        log.warning("Database check failed: %s", error)
        return False
    return True
