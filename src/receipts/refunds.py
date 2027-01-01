"""Making a refund: look up the facts, check the rules, then write it, all in one transaction."""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from receipts.models import Customer, Order, Payment, Refund
from receipts.rules import REFUND_WINDOW, Decision, OrderFacts, RefundRequest, Verdict, decide


class RefundNotAllowed(Exception):
    """The rules refuse this refund, or want a person to approve it first."""

    def __init__(self, decision: Decision) -> None:
        super().__init__("; ".join(decision.reasons))
        self.decision = decision


def order_facts(session: Session, order_id: int, now: datetime) -> OrderFacts | None:
    """Everything the rules need to know, read from the database."""
    order = session.execute(
        select(Order.customer_id, Order.status, Order.placed_at, Customer.email)
        .join(Customer)
        .where(Order.id == order_id)
    ).one_or_none()
    if order is None:
        return None

    def total(amount, *conditions) -> int:
        return int(session.scalar(select(func.coalesce(func.sum(amount), 0)).where(*conditions)))

    same_customer = select(Order.id).where(Order.customer_id == order.customer_id)
    return OrderFacts(
        customer_email=order.email,
        status=order.status,
        placed_at=order.placed_at,
        paid_baisa=total(Payment.amount_baisa, Payment.order_id == order_id),
        refunded_baisa=total(Refund.amount_baisa, Refund.order_id == order_id),
        customer_refunded_baisa=total(
            Refund.amount_baisa,
            Refund.order_id.in_(same_customer),
            Refund.created_at >= now - REFUND_WINDOW,
        ),
    )


def issue_refund(session: Session, request: RefundRequest) -> Refund:
    """Write the refund, or raise RefundNotAllowed.

    The rules are checked here even if they were checked before, because things may have changed
    since. Holding the customer's orders makes refunds to one customer happen one after another.
    """
    customer = select(Order.customer_id).where(Order.id == request.order_id).scalar_subquery()
    session.execute(
        select(Order.id).where(Order.customer_id == customer).order_by(Order.id).with_for_update()
    )
    now = datetime.now(UTC)
    decision = decide(request, order_facts(session, request.order_id, now), now)
    if decision.verdict is not Verdict.ALLOW:
        raise RefundNotAllowed(decision)

    refund = Refund(
        order_id=request.order_id, amount_baisa=decision.amount_baisa, reason=request.reason
    )
    session.add(refund)
    session.flush()
    return refund
