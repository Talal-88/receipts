import logging

from alembic import context
from psycopg import sql
from sqlalchemy import Connection, create_engine, text

from receipts.config import APP_ROLE, VERIFIER_ROLE, Settings
from receipts.models import Base

config = context.config

if config.cmd_opts is not None:  # run from the command line, so say what is happening
    logging.basicConfig(format="%(message)s")
    logging.getLogger("alembic").setLevel(logging.INFO)


def take_every_table(connection: Connection) -> None:
    """Wait for whoever is using a table, while nothing has been changed yet.

    Otherwise Postgres's own autovacuum could be in the middle of a table that a later step needs,
    and be waiting for an earlier step to be saved. Then neither of them could go on.
    """
    names = text("SELECT quote_ident(tablename) FROM pg_tables WHERE schemaname = 'public'")
    if tables := connection.scalars(names).all():
        connection.execute(text(f"LOCK TABLE {', '.join(tables)} IN ACCESS EXCLUSIVE MODE"))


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
            take_every_table(connection)
            context.run_migrations()
            set_password(connection, APP_ROLE, settings.db_app_password.get_secret_value())
            set_password(
                connection, VERIFIER_ROLE, settings.db_verifier_password.get_secret_value()
            )
    engine.dispose()


run_migrations()
