"""a task that is over stays over

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

# The attributes after LANGUAGE are repeated because replacing a function resets them.
RECORD_CHANGE = """
CREATE OR REPLACE FUNCTION record_change() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    task bigint := nullif(current_setting('receipts.task_id', true), '')::bigint;
    task_status text;
BEGIN
    IF task IS NULL THEN
        RAISE EXCEPTION 'cannot change % without a task', TG_TABLE_NAME
            USING HINT = 'Set receipts.task_id for this transaction first.';
    END IF;
    -- Hold the task's row, so that closing the task waits until this change is saved or undone.
    SELECT status INTO task_status FROM tasks WHERE id = task FOR SHARE;
    IF task_status IS DISTINCT FROM 'open' THEN
        RAISE EXCEPTION 'cannot change % for task %, which is %',
            TG_TABLE_NAME, task, coalesce(task_status, 'missing');
    END IF;
    INSERT INTO change_log (task_id, table_name, row_id, operation, old_row, new_row)
    VALUES (
        task,
        TG_TABLE_NAME,
        coalesce(NEW.id, OLD.id),
        lower(TG_OP),
        to_jsonb(OLD),
        to_jsonb(NEW)
    );
    RETURN NULL;
END;
$$
"""

RECORD_CHANGE_FOR_ANY_TASK = """
CREATE OR REPLACE FUNCTION record_change() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    task bigint := nullif(current_setting('receipts.task_id', true), '')::bigint;
BEGIN
    IF task IS NULL THEN
        RAISE EXCEPTION 'cannot change % without a task', TG_TABLE_NAME
            USING HINT = 'Set receipts.task_id for this transaction first.';
    END IF;
    INSERT INTO change_log (task_id, table_name, row_id, operation, old_row, new_row)
    VALUES (
        task,
        TG_TABLE_NAME,
        coalesce(NEW.id, OLD.id),
        lower(TG_OP),
        to_jsonb(OLD),
        to_jsonb(NEW)
    );
    RETURN NULL;
END;
$$
"""

KEEP_CLOSED = """
CREATE FUNCTION keep_closed() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    IF OLD.status IN ('refused', 'done', 'failed') THEN
        RAISE EXCEPTION 'task % is already %', OLD.id, OLD.status
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$
"""


def upgrade() -> None:
    # Tasks from before this point are over. New ones start open.
    op.add_column("tasks", sa.Column("status", sa.Text, server_default="done", nullable=False))
    op.alter_column("tasks", "status", server_default="open")
    op.create_check_constraint(
        op.f("ck_tasks_status_known"),
        "tasks",
        "status IN ('open', 'waiting', 'refused', 'done', 'failed')",
    )
    op.create_index(
        "ix_tasks_one_open",
        "tasks",
        ["status"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )
    op.execute(KEEP_CLOSED)
    op.execute("REVOKE EXECUTE ON FUNCTION keep_closed() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER keep_closed BEFORE UPDATE OF status ON tasks "
        "FOR EACH ROW EXECUTE FUNCTION keep_closed()"
    )
    op.execute(RECORD_CHANGE)


def downgrade() -> None:
    op.execute(RECORD_CHANGE_FOR_ANY_TASK)
    op.execute("DROP TRIGGER keep_closed ON tasks")
    op.execute("DROP FUNCTION keep_closed")
    op.drop_column("tasks", "status")  # takes its index and check with it
