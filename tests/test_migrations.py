from concurrent.futures import ThreadPoolExecutor

from alembic import command
from sqlalchemy import text
from sqlalchemy.orm import Session

from receipts.models import Refund, RefundCancellation, Task
from receipts.tasks import use_task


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


def test_going_back_works_with_rows_that_only_newer_tables_allow(shop, alembic_config):
    """A task that was declined, a refund that was cancelled, an email that was tried twice."""
    with Session(shop) as session, session.begin():
        session.add(Task(summary="First try", email_id=1, status="failed"))
        session.flush()
        session.add(Task(summary="Second try", email_id=1, status="declined"))
        undone = Task(summary="Refund and undo")
        session.add(undone)
        session.flush()
        use_task(session, undone.id)
        refund = Refund(order_id=1042, amount_baisa=14_900, reason="Broken")
        session.add(RefundCancellation(refund=refund))
        session.flush()
        undone.status = "done"

    command.downgrade(alembic_config, "0011")
    with shop.connect() as connection:
        tasks = connection.execute(
            text("SELECT summary, status, email_id FROM tasks WHERE id > 1 ORDER BY id")
        ).all()
    command.upgrade(alembic_config, "head")

    assert tasks == [
        ("First try", "failed", None),
        ("Second try", "refused", 1),
        ("Refund and undo", "done", None),
    ]


def test_a_migration_and_autovacuum_do_not_block_each_other(
    engine, alembic_config, wait_until_blocked
):
    """Postgres tidies up by itself now and then, and a migration may start in the middle of it."""
    with ThreadPoolExecutor() as pool:
        with engine.begin() as autovacuum:
            autovacuum.execute(text("LOCK TABLE payments IN SHARE UPDATE EXCLUSIVE MODE"))
            migration = pool.submit(command.downgrade, alembic_config, "base")
            wait_until_blocked()
            autovacuum.execute(text("ANALYZE payments"))
        migration.result(timeout=10)

    command.upgrade(alembic_config, "head")
