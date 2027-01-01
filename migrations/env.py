import logging

from alembic import context
from psycopg import sql
from sqlalchemy import Connection, create_engine

from receipts.config import APP_ROLE, VERIFIER_ROLE, Settings
from receipts.models import Base

config = context.config

if config.cmd_opts is not None:  # run from the command line, so say what is happening
    logging.basicConfig(format="%(message)s")
    logging.getLogger("alembic").setLevel(logging.INFO)


def set_password(connection: Connection, role: str, password: str) -> None:
    """Keep a login's password in step with the settings, once the role exists.

    Only its hash is sent, so the password itself cannot end up in the server's log.
    """
    raw = connection.connection.driver_connection
    exists = raw.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role]).fetchone()
    if exists and password:
        hashed = raw.pgconn.encrypt_password(password.encode(), role.encode()).decode()
        statement = sql.SQL("ALTER ROLE {} PASSWORD {}")
        raw.execute(statement.format(sql.Identifier(role), sql.Literal(hashed)))


def run_migrations() -> None:
    settings = config.attributes.get("settings") or Settings()
    engine = create_engine(settings.owner_database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
            set_password(connection, APP_ROLE, settings.db_app_password.get_secret_value())
            set_password(
                connection, VERIFIER_ROLE, settings.db_verifier_password.get_secret_value()
            )
    engine.dispose()


run_migrations()
