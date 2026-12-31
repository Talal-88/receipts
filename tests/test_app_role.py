"""What the database lets the API's login do, whatever the code tries."""

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from receipts.models import ChangeLog, Order, Product, Refund, Task
from receipts.seed import seed
from receipts.tasks import use_task


def test_app_changes_are_logged_under_its_task(engine, app_engine):
    seed(engine)

    with Session(app_engine) as session, session.begin():
        task = Task(summary="Refund order 1042")
        session.add(task)
        session.flush()
        use_task(session, task.id)
        session.add(Refund(order_id=1042, amount_baisa=14_900, reason="Arrived broken"))
        session.get_one(Order, 1044).status = "cancelled"
        session.get_one(Product, 1).stock = 39
        task_id = task.id

    with Session(app_engine) as session:
        logged = session.scalars(select(ChangeLog.table_name).where(ChangeLog.task_id == task_id))
        assert sorted(logged) == ["orders", "products", "refunds"]


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE change_log SET new_row = NULL",
        "DELETE FROM change_log",
        "TRUNCATE change_log",
        "INSERT INTO change_log (task_id, table_name, row_id, operation) "
        "VALUES (1, 'refunds', 1, 'insert')",
        "ALTER TABLE refunds DISABLE TRIGGER record_change",
        "SET session_replication_role = replica",  # the other way to skip triggers
        "DELETE FROM refunds",
        "TRUNCATE refunds",
        "UPDATE refunds SET amount_baisa = 1",
        "UPDATE orders SET customer_id = 2",
        "UPDATE products SET price_baisa = 1",
    ],
)
def test_app_login_is_refused(engine, app_engine, statement):
    seed(engine)
    with Session(engine) as session:
        entries = session.scalar(select(func.count()).select_from(ChangeLog))

    with (
        pytest.raises(ProgrammingError, match="permission denied|must be owner"),
        app_engine.begin() as connection,
    ):
        connection.execute(text(statement))

    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(ChangeLog)) == entries
