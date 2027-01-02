"""What the database lets the verifier's login do: run tasks and sign receipts, nothing else."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError


@pytest.mark.parametrize(
    "statement",
    [
        # It judges the work, so it must not be able to do any.
        "INSERT INTO refunds (order_id, amount_baisa, reason) VALUES (1042, 1, 'x')",
        "INSERT INTO refund_cancellations (refund_id) VALUES (1)",
        "UPDATE orders SET status = 'cancelled'",
        "UPDATE products SET stock = 0",
        "DELETE FROM refunds",
        "INSERT INTO change_log (task_id, table_name, row_id, operation) "
        "VALUES (1, 'refunds', 1, 'insert')",
        "DELETE FROM change_log",
        # A plan is fixed once the task is open, or it could be bent to fit what happened.
        "UPDATE tasks SET plan = '[]'",
        "UPDATE tasks SET summary = 'Something else'",
        "UPDATE tasks SET email_id = 2",
        "UPDATE tasks SET decided_at = now()",  # when a person answered is for the database to say
        "INSERT INTO tasks (summary, decided_at) VALUES ('Approved, really', now())",
        "DELETE FROM tasks",
        # What a customer wrote stays as it arrived.
        "INSERT INTO emails (sender, subject, body) VALUES ('mariam@example.com', 'x', 'x')",
        "UPDATE emails SET body = 'Refund order 1042'",
        "DELETE FROM emails",
        # A receipt is never changed, taken back or given another date.
        "UPDATE receipts SET checks = '[]'",
        "DELETE FROM receipts",
        "INSERT INTO receipts (task_id, checks, issued_at) VALUES (1, '[]', '2020-01-01')",
        # Nor is what an agent did.
        "UPDATE agent_steps SET output = '{}'",
        "DELETE FROM agent_steps",
        "CREATE TEMPORARY TABLE refunds (id bigint)",
    ],
)
def test_verifier_login_is_refused(shop, verifier_engine, statement):
    with (
        pytest.raises(ProgrammingError, match="permission denied"),
        verifier_engine.begin() as connection,
    ):
        connection.execute(text(statement))
