import logging

from alembic import context
from sqlalchemy import create_engine

from receipts.config import Settings
from receipts.models import Base

config = context.config

if config.cmd_opts is not None:  # run from the command line, so say what is happening
    logging.basicConfig(format="%(message)s")
    logging.getLogger("alembic").setLevel(logging.INFO)


def run_migrations() -> None:
    settings = config.attributes.get("settings") or Settings()
    engine = create_engine(settings.database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations()
