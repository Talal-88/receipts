from alembic import command
from sqlalchemy import text


def test_migrations_match_the_models(database, alembic_config):
    command.check(alembic_config)  # raises if a model changed without a migration


def test_migrations_can_be_undone_and_applied_again(database, alembic_config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")


def test_tasks_from_before_they_had_a_status_count_as_over(engine, alembic_config):
    command.downgrade(alembic_config, "0007")
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO tasks (summary) VALUES ('Old one'), ('Old two')"))

    command.upgrade(alembic_config, "head")

    with engine.connect() as connection:
        assert connection.scalars(text("SELECT status FROM tasks")).all() == ["done", "done"]
