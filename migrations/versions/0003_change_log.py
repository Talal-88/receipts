"""change log written by triggers

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

SHOP_TABLES = ("customers", "products", "orders", "order_items", "payments", "refunds")

RECORD_CHANGE = """
CREATE FUNCTION record_change() RETURNS trigger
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
        "change_log",
        sa.Column("id", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("table_name", sa.Text, nullable=False),
        sa.Column("row_id", sa.BigInteger, nullable=False),
        sa.Column("operation", sa.Text, nullable=False),
        sa.Column("old_row", postgresql.JSONB),
        sa.Column("new_row", postgresql.JSONB),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "operation IN ('insert', 'update', 'delete')",
            name=op.f("ck_change_log_operation_known"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_change_log")),
    )
    op.create_index("ix_change_log_table_name_row_id", "change_log", ["table_name", "row_id"])
    op.execute(RECORD_CHANGE)
    for table in SHOP_TABLES:
        op.execute(
            f"CREATE TRIGGER record_change AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION record_change()"
        )


def downgrade() -> None:
    for table in SHOP_TABLES:
        op.execute(f"DROP TRIGGER record_change ON {table}")
    op.execute("DROP FUNCTION record_change")
    op.drop_table("change_log")
