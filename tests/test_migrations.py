from alembic import command


def test_migrations_match_the_models(database, alembic_config):
    command.check(alembic_config)  # raises if a model changed without a migration


def test_migrations_can_be_undone_and_applied_again(database, alembic_config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
