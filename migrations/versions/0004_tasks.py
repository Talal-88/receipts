"""every change belongs to a task

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# The task is a setting that lasts for one transaction. Once that ends it reads as empty.
RECORD_CHANGE_WITH_TASK = """
CREATE OR REPLACE FUNCTION record_change() RETURNS trigger
LANGUAGE plpgsql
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

RECORD_CHANGE_WITHOUT_TASK = """
CREATE OR REPLACE FUNCTION record_change() RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    INSERT INTO change_log (table_name, row_id, operation, old_row, new_row)
    VALUES (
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


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("id", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tasks")),
    )
    op.add_column("change_log", sa.Column("task_id", sa.BigInteger, nullable=False))
    op.create_foreign_key(
        op.f("fk_change_log_task_id_tasks"), "change_log", "tasks", ["task_id"], ["id"]
    )
    op.create_index(op.f("ix_change_log_task_id"), "change_log", ["task_id"])
    op.execute(RECORD_CHANGE_WITH_TASK)


def downgrade() -> None:
    op.execute(RECORD_CHANGE_WITHOUT_TASK)
    op.drop_column("change_log", "task_id")  # takes its index and foreign key with it
    op.drop_table("tasks")
