"""Plain code on both sides of the planner.

Before it: which orders an email can be about, so the planner only gets to see those. After it:
whether the plan adds up. The planner is a model and can be wrong, so nothing is done on its word.
"""

from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from receipts.agents.triage import EmailForm
from receipts.models import Customer, Order, OrderItem, Product
from receipts.money import omr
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


@dataclass(frozen=True)
class Judgement:
    """What may happen with a plan: carry it out, or ask a person, who then needs the reasons."""

    verdict: Verdict
    refunds: tuple[RefundRequest, ...] = ()  # empty if there is nothing fit to be approved
    reasons: tuple[str, ...] = ()


def find_orders(session: Session, sender: str, form: EmailForm, asked_at: datetime) -> Search:
    """The orders the email names, or else the sender's newest order that fits."""
    named = list(dict.fromkeys(form.order_numbers))
    # One amount for several orders says nothing about any one of them.
    amount = None if len(named) > 1 else form.amount_baisa
    allowed, refused = [], []
    for number in named or recent_orders(session, sender, asked_at):
        facts = order_facts(session, number)
        request = RefundRequest(
            order_id=number,
            customer_email=sender,
            reason=form.problem,
            asked_at=asked_at,
            amount_baisa=amount,
        )
        decision = decide(request, facts)
        if decision.verdict is Verdict.REFUSE:
            refused += decision.reasons
        else:
            allowed.append(Candidate(number, facts, items_of(session, number)))
    if not allowed:
        nothing = f"This customer ordered nothing in the {REFUND_WINDOW.days} days before the email"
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


def recent_orders(session: Session, sender: str, asked_at: datetime) -> list[int]:
    """What the sender had ordered by then and is not too old for a refund, the newest first."""
    rows = session.execute(
        select(Order.id, Customer.email)
        .join(Customer)
        .where(
            or_(Customer.email == sender, func.lower(Customer.email) == sender.strip().lower()),
            Order.placed_at.between(asked_at - REFUND_WINDOW, asked_at),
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


def check_plan(
    plan: RefundPlan, search: Search, form: EmailForm, sender: str, asked_at: datetime
) -> Judgement:
    """Work out what the plan should be and compare. Only a plan without any doubt is allowed."""
    orders = {order.order_id: order for order in search.orders}
    if sorted(refund.order_id for refund in plan.refunds) != sorted(orders):
        once = " and ".join(f"order {number} once" for number in orders)
        given = ", ".join(str(refund.order_id) for refund in plan.refunds) or "none"
        problem = f"The plan should refund {once}, but the orders in it are: {given}"
        return Judgement(Verdict.ASK, reasons=(problem, *search.refused, *search.unclear))

    wrong: list[str] = []
    doubts = [*search.refused, *search.unclear]
    requests = []
    for refund in plan.refunds:
        order = orders[refund.order_id]
        least, most = 1, order.left_baisa
        if len(orders) == 1:  # the form does not say which product belongs to which order
            least, most, unclear = fair_amount(form, order)
            doubts += unclear
        if not least <= refund.amount_baisa <= most:
            right = omr(least) if least == most else f"from {omr(least)} to {omr(most)}"
            wrong.append(
                f"The plan refunds {omr(refund.amount_baisa)} on order {order.order_id}, "
                f"but it should be {right}"
            )
        request = RefundRequest(
            order_id=order.order_id,
            customer_email=sender,
            reason=form.problem,
            asked_at=asked_at,
            amount_baisa=refund.amount_baisa,
        )
        decision = decide(request, order.facts)
        (wrong if decision.verdict is Verdict.REFUSE else doubts).extend(decision.reasons)
        requests.append(request)
    if wrong:
        return Judgement(Verdict.ASK, reasons=(*wrong, *doubts))
    return Judgement(Verdict.ASK if doubts else Verdict.ALLOW, tuple(requests), tuple(doubts))


def fair_amount(form: EmailForm, order: Candidate) -> tuple[int, int, list[str]]:
    """The least and the most that the email can mean, and what is unclear about it."""
    left = order.left_baisa
    least = most = left
    unclear = []
    if wanted := wanted_items(form):
        least = most = 0
        for product, quantity in wanted.items():
            prices = sorted(
                item.unit_price_baisa
                for item in order.items
                if item.product == product
                for _ in range(item.quantity)
            )
            if len(prices) < (quantity or 1):
                unclear.append(f"Order {order.order_id} has fewer of {product} than the email says")
            least += sum(prices[: quantity or 1])
            most += sum(prices[-(quantity or len(prices)) :])
        least, most = min(least, left), min(most, left)

    asked = form.amount_baisa
    if asked is not None and asked <= most:
        least = most = asked
    elif asked is not None:
        unclear.append(
            f"The email asks for {omr(asked)}, but the products it names cost {omr(most)}"
        )
    elif least != most:
        unclear.append(
            f"The email does not make clear how much it asks for: {omr(least)} to {omr(most)}"
        )
    return least, most, unclear
