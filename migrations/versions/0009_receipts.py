"""receipts, and a separate login that checks the work

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

TABLES = "customers, products, orders, order_items, payments, refunds, tasks, change_log, receipts"

# Roles are shared by every database on the server, so it may already exist.
CREATE_ROLE = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'receipts_verifier') THEN
        CREATE ROLE receipts_verifier LOGIN;
    END IF;
END
$$
"""


def upgrade() -> None:
    for column in ("plan", "notes"):
        op.add_column(
            "tasks", sa.Column(column, JSONB, server_default=sa.text("'[]'"), nullable=False)
        )
    op.create_table(
        "receipts",
        sa.Column("id", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("task_id", sa.BigInteger, nullable=False),
        sa.Column("checks", JSONB, nullable=False),
        sa.Column(
            "issued_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_receipts")),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], name=op.f("fk_receipts_task_id_tasks")),
        sa.UniqueConstraint("task_id", name=op.f("uq_receipts_task_id")),
    )
    op.execute(CREATE_ROLE)  # its password comes from the settings, see env.py
    op.execute(f"GRANT SELECT ON {TABLES} TO receipts_verifier")
    op.execute("GRANT INSERT (summary, status, plan, notes) ON tasks TO receipts_verifier")
    op.execute("GRANT UPDATE (status, notes) ON tasks TO receipts_verifier")
    op.execute("GRANT INSERT (task_id, checks) ON receipts TO receipts_verifier")
    # Whoever does the work no longer has a say in which tasks there are.
    op.execute("REVOKE INSERT ON tasks FROM receipts_app")
    op.execute("GRANT SELECT ON receipts TO receipts_app")


def downgrade() -> None:
    op.execute("GRANT INSERT ON tasks TO receipts_app")
    op.execute(f"REVOKE ALL ON {TABLES} FROM receipts_verifier")  # column grants go too
    op.drop_table("receipts")
    op.drop_column("tasks", "notes")
    op.drop_column("tasks", "plan")
