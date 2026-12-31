"""a login for the app that cannot edit the change log

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABLES = "customers, products, orders, order_items, payments, refunds, tasks, change_log"

# Roles are shared by every database on the server, so it may already exist.
CREATE_ROLE = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'receipts_app') THEN
        CREATE ROLE receipts_app LOGIN;
    END IF;
END
$$
"""


def upgrade() -> None:
    op.execute(CREATE_ROLE)  # its password comes from the settings, see env.py
    # The trigger now writes the log with the owner's rights, so the app needs none on it.
    op.execute(
        "ALTER FUNCTION record_change() "
        "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
    )
    op.execute(f"GRANT SELECT ON {TABLES} TO receipts_app")
    op.execute("GRANT INSERT ON tasks, refunds TO receipts_app")
    op.execute("GRANT UPDATE (status) ON orders TO receipts_app")
    op.execute("GRANT UPDATE (stock) ON products TO receipts_app")


def downgrade() -> None:
    op.execute(f"REVOKE ALL ON {TABLES} FROM receipts_app")  # column grants go too
    op.execute("ALTER FUNCTION record_change() SECURITY INVOKER RESET search_path")
