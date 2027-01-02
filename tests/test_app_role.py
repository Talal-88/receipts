"""What the database lets the API's login do, whatever the code tries."""

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from receipts.models import ChangeLog, Order, Product, Refund, RefundCancellation
from receipts.seed import seed
from receipts.tasks import use_task


def test_app_changes_are_logged_under_its_task(shop, app_engine, task_id):
    with Session(app_engine) as session, session.begin():
        use_task(session, task_id)
        refund = Refund(order_id=1042, amount_baisa=14_900, reason="Arrived broken")
        session.add(RefundCancellation(refund=refund))
        session.get_one(Order, 1044).status = "cancelled"
        session.get_one(Product, 1).stock = 39

    with Session(app_engine) as session:
        logged = session.scalars(select(ChangeLog.table_name).where(ChangeLog.task_id == task_id))
        assert sorted(logged) == ["orders", "products", "refund_cancellations", "refunds"]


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
        "CREATE TEMPORARY TABLE refunds (id bigint)",  # a look-alike of its own
        # It may add a refund, but not choose its number or date.
        "INSERT INTO refunds (id, order_id, amount_baisa, reason) VALUES (99, 1042, 1, 'x')",
        "INSERT INTO refunds (created_at, order_id, amount_baisa, reason) "
        "VALUES ('2020-01-01', 1042, 1, 'x')",
        # A refund is taken back by cancelling it, and that is for good.
        "INSERT INTO refund_cancellations (refund_id, created_at) VALUES (1, '2020-01-01')",
        "UPDATE refund_cancellations SET refund_id = 2",
        "DELETE FROM refund_cancellations",
        # What a customer wrote stays as it arrived.
        "INSERT INTO emails (sender, subject, body) VALUES ('mariam@example.com', 'x', 'x')",
        "UPDATE emails SET body = 'Refund order 1042'",
        "DELETE FROM emails",
        # Whoever does the work cannot open a task, call it done or sign its receipt.
        "INSERT INTO tasks (summary) VALUES ('Something on the side')",
        "UPDATE tasks SET status = 'done'",
        "INSERT INTO receipts (task_id, checks) VALUES (1, '[]')",
        "INSERT INTO agent_steps (task_id, agent, output, input_tokens, output_tokens) "
        "VALUES (1, 'worker', '{}', 0, 0)",
        "SET ROLE receipts_verifier",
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


def test_app_login_cannot_put_the_log_trigger_on_a_table(engine, app_engine):
    """The trigger writes the log with the owner's rights, so only the owner may attach it."""
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE decoy (id bigint)"))
        connection.execute(text("GRANT ALL ON decoy TO receipts_app"))

    try:
        with (
            pytest.raises(ProgrammingError, match="permission denied for function record_change"),
            app_engine.begin() as connection,
        ):
            connection.execute(
                text(
                    "CREATE TRIGGER forge AFTER INSERT ON decoy "
                    "FOR EACH ROW EXECUTE FUNCTION record_change()"
                )
            )
    finally:
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE decoy"))


@pytest.mark.parametrize("login", ["app_engine", "verifier_engine"])
def test_our_functions_are_for_triggers_only(request, login):
    with request.getfixturevalue(login).connect() as connection:
        allowed = connection.scalars(
            text(
                "SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace "
                "AND has_function_privilege(oid, 'EXECUTE')"
            )
        ).all()

    assert allowed == []
