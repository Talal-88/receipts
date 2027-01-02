"""what each agent did for a task

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_steps",
        sa.Column("id", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("task_id", sa.BigInteger, nullable=False),
        sa.Column("agent", sa.Text, nullable=False),
        sa.Column("output", sa.JSON, nullable=False),
        sa.Column("input_tokens", sa.BigInteger, nullable=False),
        sa.Column("output_tokens", sa.BigInteger, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_steps")),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], name=op.f("fk_agent_steps_task_id_tasks")
        ),
    )
    op.create_index(op.f("ix_agent_steps_task_id"), "agent_steps", ["task_id"])
    op.execute("GRANT SELECT ON agent_steps TO receipts_app, receipts_verifier")
    # Written once, like a receipt: nobody but the owner can change or delete a step.
    op.execute(
        "GRANT INSERT (task_id, agent, output, input_tokens, output_tokens) "
        "ON agent_steps TO receipts_verifier"
    )


def downgrade() -> None:
    op.drop_table("agent_steps")
