"""Reading an order, along with everything that has happened to it."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import ColumnElement, and_, or_, select

from receipts.api.common import Change, DatabaseSession, RowNumber, logged_changes
from receipts.models import ChangeLog, Order, Refund, RefundCancellation

router = APIRouter(prefix="/api/orders")


class Item(BaseModel):
    product: str
    quantity: int
    unit_price_baisa: int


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


def about_order(order_id: int) -> ColumnElement[bool]:
    """Matches logged changes to the order's own row and to its items, payments and refunds."""
    its_rows = {"order_id": order_id}
    cancellations = select(RefundCancellation.id).join(Refund).where(Refund.order_id == order_id)
    return or_(
        and_(ChangeLog.table_name == "orders", ChangeLog.row_id == order_id),
        and_(ChangeLog.table_name == "refund_cancellations", ChangeLog.row_id.in_(cancellations)),
        and_(
            ChangeLog.table_name.in_(["order_items", "payments", "refunds"]),
            or_(ChangeLog.new_row.contains(its_rows), ChangeLog.old_row.contains(its_rows)),
        ),
    )


@router.get("/{order_id}", responses={404: {"description": "No such order"}})
def show_order(order_id: RowNumber, session: DatabaseSession) -> OrderDetail:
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
        refunded_baisa=sum(r.amount_baisa for r in order.refunds if r.cancellation is None),
        history=logged_changes(session, about_order(order.id)),
    )
