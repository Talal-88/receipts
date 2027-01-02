"""an inbox, and the email a task is about

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "emails",
        sa.Column("id", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("sender", sa.Text, nullable=False),
        sa.Column("subject", sa.Text, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column(
            "received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("char_length(sender) <= 320", name=op.f("ck_emails_sender_length")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_emails")),
    )
    op.add_column("tasks", sa.Column("email_id", sa.BigInteger))
    op.create_foreign_key(op.f("fk_tasks_email_id_emails"), "tasks", "emails", ["email_id"], ["id"])
    op.create_unique_constraint(op.f("uq_tasks_email_id"), "tasks", ["email_id"])
    # Read only for both logins: what a customer wrote stays as it arrived.
    op.execute("GRANT SELECT ON emails TO receipts_app, receipts_verifier")
    op.execute("GRANT INSERT (email_id) ON tasks TO receipts_verifier")


def downgrade() -> None:
    op.drop_column("tasks", "email_id")  # takes its constraints and its grant with it
    op.drop_table("emails")
