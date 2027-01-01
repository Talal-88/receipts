"""Finds the orders an email can be about, so the planner only gets to see those."""

from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from receipts.agents.triage import EmailForm
from receipts.models import Customer, Order, OrderItem, Product
from receipts.refunds import order_facts
from receipts.rules import (
    REFUND_WINDOW,
    Number,
    OrderFacts,
    RefundRequest,
    Verdict,
    decide,
    same_address,
)


class PlannedRefund(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    order_id: Number
    amount_baisa: Number


class RefundPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    refunds: list[PlannedRefund]


@dataclass(frozen=True)
class Item:
    product: str  # its code
    name: str
    quantity: int
    unit_price_baisa: int  # when it was ordered


@dataclass(frozen=True)
class Candidate:
    """An order that the email can be about and that the rules do not refuse."""

    order_id: int
    facts: OrderFacts
    items: tuple[Item, ...]

    @property
    def left_baisa(self) -> int:
        return self.facts.paid_baisa - self.facts.refunded_baisa

    def count(self, product: str) -> int:
        return sum(item.quantity for item in self.items if item.product == product)


@dataclass(frozen=True)
class Search:
    orders: tuple[Candidate, ...] = ()
    refused: tuple[str, ...] = ()  # what the rules say about the others
    unclear: tuple[str, ...] = ()  # why a person has to look, whatever the plan will be


def find_orders(session: Session, sender: str, form: EmailForm, now: datetime) -> Search:
    """The orders the email names, or else the sender's newest order that fits."""
    named = list(dict.fromkeys(form.order_numbers))
    # One amount for several orders says nothing about any one of them.
    amount = None if len(named) > 1 else form.amount_baisa
    allowed, refused = [], []
    for number in named or recent_orders(session, sender, now):
        facts = order_facts(session, number, now)
        request = RefundRequest(
            order_id=number, customer_email=sender, reason=form.problem, amount_baisa=amount
        )
        decision = decide(request, facts, now)
        if decision.verdict is Verdict.REFUSE:
            refused += decision.reasons
        else:
            allowed.append(Candidate(number, facts, items_of(session, number)))
    if not allowed:
        nothing = f"This customer has ordered nothing in the last {REFUND_WINDOW.days} days"
        return Search(refused=tuple(refused or [nothing]))

    wanted = wanted_items(form)
    if named:
        fits = [order for order in allowed if not wanted or any(map(order.count, wanted))]
        unclear = [
            f"Order {order.order_id} has none of the products that the email names"
            for order in allowed
            if order not in fits
        ]
        if len(named) > 1:
            unclear.append("The email asks for a refund on more than one order")
        return Search(tuple(fits), tuple(refused), tuple(unclear))

    fits = [o for o in allowed if all(o.count(item) >= (n or 1) for item, n in wanted.items())]
    if not fits:
        return Search(
            unclear=("No order that could be refunded has the products that the email names",)
        )
    if len(fits) == 1:
        return Search(tuple(fits))
    numbers = ", ".join(str(order.order_id) for order in fits)
    return Search(
        (fits[0],),
        unclear=(f"The email names no order and several fit: {numbers}. This is the newest",),
    )


def recent_orders(session: Session, sender: str, now: datetime) -> list[int]:
    """The sender's orders that are not too old for a refund, the newest first."""
    rows = session.execute(
        select(Order.id, Customer.email)
        .join(Customer)
        .where(
            or_(Customer.email == sender, func.lower(Customer.email) == sender.strip().lower()),
            Order.placed_at >= now - REFUND_WINDOW,
        )
        .order_by(Order.placed_at.desc(), Order.id.desc())
    )
    return [order_id for order_id, email in rows if same_address(sender, email)]


def items_of(session: Session, order_id: int) -> tuple[Item, ...]:
    rows = session.execute(
        select(Product.sku, Product.name, OrderItem.quantity, OrderItem.unit_price_baisa)
        .join(Product)
        .where(OrderItem.order_id == order_id)
        .order_by(OrderItem.id)
    )
    return tuple(Item(*row) for row in rows)


def wanted_items(form: EmailForm) -> dict[str, int | None]:
    """How many of each product the email is about, None where that is unclear."""
    wanted: dict[str, int | None] = {}
    for item in form.items:
        so_far = wanted.get(item.product, 0)  # a product can be on the form twice
        wanted[item.product] = None if None in (so_far, item.quantity) else so_far + item.quantity
    return wanted
