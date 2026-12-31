"""Reading an order, along with everything that has happened to it."""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, joinedload

from receipts.models import ChangeLog, Order

router = APIRouter(prefix="/api/orders")

# Anything outside what the id column can hold is refused before it reaches the database.
OrderNumber = Annotated[int, Path(ge=1, le=2**63 - 1)]


class Item(BaseModel):
    product: str
    quantity: int
    unit_price_baisa: int


class Change(BaseModel):
    task_id: int
    task: str
    table: str
    row_id: int
    operation: Literal["insert", "update", "delete"]
    before: dict | None
    after: dict | None
    changed_at: datetime


class OrderDetail(BaseModel):
    id: int
    customer: str
    status: str
    placed_at: datetime
    currency: Literal["OMR"] = "OMR"  # amounts are in baisa: 1000 to the rial
    items: list[Item]
    total_baisa: int
    paid_baisa: int
    refunded_baisa: int
    history: list[Change]


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session


def order_history(session: Session, order_id: int) -> list[Change]:
    """Logged changes to the order's own row and to its items, payments and refunds."""
    its_rows = {"order_id": order_id}
    entries = session.scalars(
        select(ChangeLog)
        .options(joinedload(ChangeLog.task))
        .where(
            or_(
                and_(ChangeLog.table_name == "orders", ChangeLog.row_id == order_id),
                and_(
                    ChangeLog.table_name.in_(["order_items", "payments", "refunds"]),
                    or_(
                        ChangeLog.new_row.contains(its_rows),
                        ChangeLog.old_row.contains(its_rows),
                    ),
                ),
            )
        )
        .order_by(ChangeLog.id)
    )
    return [
        Change(
            task_id=entry.task_id,
            task=entry.task.summary,
            table=entry.table_name,
            row_id=entry.row_id,
            operation=entry.operation,
            before=entry.old_row,
            after=entry.new_row,
            changed_at=entry.changed_at,
        )
        for entry in entries
    ]


@router.get("/{order_id}", responses={404: {"description": "No such order"}})
def show_order(
    order_id: OrderNumber, session: Annotated[Session, Depends(get_session)]
) -> OrderDetail:
    order = session.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"There is no order {order_id}")
    items = [
        Item(
            product=item.product.name,
            quantity=item.quantity,
            unit_price_baisa=item.unit_price_baisa,
        )
        for item in order.items
    ]
    return OrderDetail(
        id=order.id,
        customer=order.customer.name,
        status=order.status,
        placed_at=order.placed_at,
        items=items,
        total_baisa=sum(item.quantity * item.unit_price_baisa for item in items),
        paid_baisa=sum(payment.amount_baisa for payment in order.payments),
        refunded_baisa=sum(refund.amount_baisa for refund in order.refunds),
        history=order_history(session, order.id),
    )
