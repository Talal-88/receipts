"""a refund can be cancelled, but not deleted

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

# A day after the refund the money counts as sent. Cancelling it then would let the same money be
# paid out a second time.
LIMIT_CANCELLATIONS = """
CREATE FUNCTION limit_cancellations() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    PERFORM FROM refunds
        WHERE id = NEW.refund_id AND created_at < clock_timestamp() - interval '24 hours';
    IF FOUND THEN
        RAISE EXCEPTION 'refund % is older than 24 hours, so it cannot be cancelled', NEW.refund_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

LIMIT_REFUNDS = """
CREATE OR REPLACE FUNCTION limit_refunds() RETURNS trigger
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
        FROM refunds WHERE order_id = NEW.order_id AND id <> NEW.id{and_not_cancelled};
    IF refunded + NEW.amount_baisa > paid THEN
        RAISE EXCEPTION 'order % has % baisa left to refund, not %',
            NEW.order_id, paid - refunded, NEW.amount_baisa
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$
"""
AND_NOT_CANCELLED = """
        AND NOT EXISTS (SELECT FROM refund_cancellations WHERE refund_id = refunds.id)"""


def upgrade() -> None:
    op.create_table(
        "refund_cancellations",
        sa.Column("id", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("refund_id", sa.BigInteger, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refund_cancellations")),
        sa.ForeignKeyConstraint(
            ["refund_id"], ["refunds.id"], name=op.f("fk_refund_cancellations_refund_id_refunds")
        ),
        sa.UniqueConstraint("refund_id", name=op.f("uq_refund_cancellations_refund_id")),
    )
    op.execute(LIMIT_CANCELLATIONS)
    op.execute("REVOKE EXECUTE ON FUNCTION limit_cancellations() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER limit_cancellations BEFORE INSERT ON refund_cancellations "
        "FOR EACH ROW EXECUTE FUNCTION limit_cancellations()"
    )
    op.execute(
        "CREATE TRIGGER record_change AFTER INSERT OR UPDATE OR DELETE ON refund_cancellations "
        "FOR EACH ROW EXECUTE FUNCTION record_change()"
    )
    op.execute(LIMIT_REFUNDS.format(and_not_cancelled=AND_NOT_CANCELLED))
    op.execute("GRANT SELECT ON refund_cancellations TO receipts_app, receipts_verifier")
    op.execute("GRANT INSERT (refund_id) ON refund_cancellations TO receipts_app")


def downgrade() -> None:
    """Every refund counts again, cancelled or not. The change log still tells which were."""
    op.execute(LIMIT_REFUNDS.format(and_not_cancelled=""))
    op.drop_table("refund_cancellations")  # takes its triggers and grants with it
    op.execute("DROP FUNCTION limit_cancellations")
