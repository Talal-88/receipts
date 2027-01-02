"""Decides whether a refund is refused, allowed, or waits for a person.

This is plain code with no model in it, so nothing written in an email can talk it round.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field

from receipts.money import omr

APPROVAL_LIMIT_BAISA = 20_000
REFUND_WINDOW = timedelta(days=30)

Number = Annotated[int, Field(ge=1, le=2**63 - 1)]  # what the database can hold


def one_line(text: str) -> str:
    """A customer's words end up in logs and on screens, so keep them printable and short."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


class RefundRequest(BaseModel):
    """What a customer asks for, and when. The time is our own, the rest is not trusted."""

    model_config = ConfigDict(frozen=True)

    order_id: Number
    customer_email: Annotated[str, Field(max_length=320)]
    reason: Annotated[str, Field(max_length=500), AfterValidator(one_line), Field(min_length=1)]
    asked_at: AwareDatetime
    # Left out, it means everything that has not been refunded yet.
    amount_baisa: Number | None = None


@dataclass(frozen=True)
class OrderFacts:
    """What the database says about an order, whatever the customer says."""

    customer_email: str
    status: str
    placed_at: datetime
    paid_baisa: int
    refunded_baisa: int
    customer_refunded_baisa: int  # on all of this customer's orders, within the refund window
    turned_down: bool  # whether a person declined a refund on this order, or took one back


class Verdict(StrEnum):
    REFUSE = "refuse"
    ASK = "ask"  # a person has to approve it first
    ALLOW = "allow"


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    amount_baisa: int = 0
    reasons: tuple[str, ...] = ()


def decide(request: RefundRequest, order: OrderFacts | None) -> Decision:
    number = request.order_id
    if order is None or not same_address(request.customer_email, order.customer_email):
        # The same answer either way, so nobody can find out which orders other people have.
        return refuse(f"This customer has no order {number}")
    if order.status != "delivered":
        return refuse(f"Order {number} is {order.status}, not delivered")
    # The day the customer asked is what counts, however long the answer takes.
    if request.asked_at - order.placed_at > REFUND_WINDOW:
        return refuse(f"Order {number} was placed more than {REFUND_WINDOW.days} days ago")

    left = order.paid_baisa - order.refunded_baisa
    if left <= 0:
        return refuse(f"There is nothing left to refund on order {number}")
    amount = left if request.amount_baisa is None else request.amount_baisa
    if amount > left:
        return refuse(f"Only {omr(left)} is left to refund on order {number}")

    waits_because = []
    if order.refunded_baisa > 0:
        waits_because.append(f"Order {number} already has a refund")
    if order.turned_down:
        # Otherwise asking again, or for a little less, would be enough to get around a person's no.
        waits_because.append(f"A person declined or took back a refund on order {number} before")
    # Counted per customer: a limit on each refund alone could be passed in small steps.
    total = order.customer_refunded_baisa + amount
    if total > APPROVAL_LIMIT_BAISA:
        waits_because.append(
            f"The customer's refunds within {REFUND_WINDOW.days} days would come to {omr(total)}, "
            f"over the limit of {omr(APPROVAL_LIMIT_BAISA)}"
        )
    return Decision(Verdict.ASK if waits_because else Verdict.ALLOW, amount, tuple(waits_because))


def refuse(reason: str) -> Decision:
    return Decision(Verdict.REFUSE, reasons=(reason,))


def same_address(given: str, known: str) -> bool:
    """Ignore case for plain ASCII only: some other letters turn into ASCII when lowercased."""
    if given.isascii() and known.isascii():
        return given.strip().lower() == known.lower()
    return given == known
