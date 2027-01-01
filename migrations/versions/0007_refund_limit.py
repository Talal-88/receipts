"""an order never gives back more than was paid

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

LIMIT_REFUNDS = """
CREATE FUNCTION limit_refunds() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    paid numeric;
    refunded numeric;
BEGIN
    -- Hold the order, so that two refunds at the same moment cannot both see the same money left.
    PERFORM FROM orders WHERE id = NEW.order_id FOR UPDATE;
    SELECT coalesce(sum(amount_baisa), 0) INTO paid
        FROM payments WHERE order_id = NEW.order_id;
    SELECT coalesce(sum(amount_baisa), 0) INTO refunded
        FROM refunds WHERE order_id = NEW.order_id AND id <> NEW.id;
    IF refunded + NEW.amount_baisa > paid THEN
        RAISE EXCEPTION 'order % has % baisa left to refund, not %',
            NEW.order_id, paid - refunded, NEW.amount_baisa
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$
"""


def upgrade() -> None:
    op.execute(LIMIT_REFUNDS)
    op.execute("REVOKE EXECUTE ON FUNCTION limit_refunds() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER limit_refunds BEFORE INSERT OR UPDATE OF order_id, amount_baisa ON refunds "
        "FOR EACH ROW EXECUTE FUNCTION limit_refunds()"
    )
    # The app may add a refund, but its number and date come from the database.
    op.execute("REVOKE INSERT ON refunds FROM receipts_app")
    op.execute("GRANT INSERT (order_id, amount_baisa, reason) ON refunds TO receipts_app")


def downgrade() -> None:
    op.execute("REVOKE INSERT (order_id, amount_baisa, reason) ON refunds FROM receipts_app")
    op.execute("GRANT INSERT ON refunds TO receipts_app")
    op.execute("DROP TRIGGER limit_refunds ON refunds")
    op.execute("DROP FUNCTION limit_refunds")
