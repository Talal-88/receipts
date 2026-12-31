"""orders, payments and refunds

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _id(start: int = 1) -> sa.Column:
    return sa.Column("id", sa.BigInteger, sa.Identity(start=start), nullable=False)


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _reference(table: str, column: str, target: str) -> sa.ForeignKeyConstraint:
    name = op.f(f"fk_{table}_{column}_{target}")
    return sa.ForeignKeyConstraint([column], [f"{target}.id"], name=name)


def upgrade() -> None:
    op.create_table(
        "orders",
        _id(start=1001),
        sa.Column("customer_id", sa.BigInteger, nullable=False),
        sa.Column("status", sa.Text, server_default="placed", nullable=False),
        _now("placed_at"),
        sa.CheckConstraint(
            "status IN ('placed', 'shipped', 'delivered', 'cancelled')",
            name=op.f("ck_orders_status_known"),
        ),
        _reference("orders", "customer_id", "customers"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
    )
    op.create_table(
        "order_items",
        _id(),
        sa.Column("order_id", sa.BigInteger, nullable=False),
        sa.Column("product_id", sa.BigInteger, nullable=False),
        sa.Column("quantity", sa.BigInteger, nullable=False),
        sa.Column("unit_price_baisa", sa.BigInteger, nullable=False),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_order_items_quantity_positive")),
        sa.CheckConstraint("unit_price_baisa > 0", name=op.f("ck_order_items_unit_price_positive")),
        _reference("order_items", "order_id", "orders"),
        _reference("order_items", "product_id", "products"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_items")),
    )
    op.create_table(
        "payments",
        _id(),
        sa.Column("order_id", sa.BigInteger, nullable=False),
        sa.Column("amount_baisa", sa.BigInteger, nullable=False),
        _now("paid_at"),
        sa.CheckConstraint("amount_baisa > 0", name=op.f("ck_payments_amount_positive")),
        _reference("payments", "order_id", "orders"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payments")),
    )
    op.create_table(
        "refunds",
        _id(),
        sa.Column("order_id", sa.BigInteger, nullable=False),
        sa.Column("amount_baisa", sa.BigInteger, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        _now("created_at"),
        sa.CheckConstraint("amount_baisa > 0", name=op.f("ck_refunds_amount_positive")),
        _reference("refunds", "order_id", "orders"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refunds")),
    )
    op.create_index(op.f("ix_orders_customer_id"), "orders", ["customer_id"])
    for table in ("order_items", "payments", "refunds"):
        op.create_index(op.f(f"ix_{table}_order_id"), table, ["order_id"])


def downgrade() -> None:
    for table in ("refunds", "payments", "order_items", "orders"):
        op.drop_table(table)
