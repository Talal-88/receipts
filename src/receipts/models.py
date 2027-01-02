"""The shop's tables. Money is in baisa: 1 OMR is 1000 baisa."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    FetchedValue,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Predictable constraint names, so migrations can refer to them.
NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map = {int: BigInteger, str: Text, datetime: DateTime(timezone=True)}


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    name: Mapped[str]
    email: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("price_baisa > 0", name="price_positive"),
        CheckConstraint("stock >= 0", name="stock_not_negative"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    sku: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    price_baisa: Mapped[int]
    stock: Mapped[int]


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('placed', 'shipped', 'delivered', 'cancelled')", name="status_known"
        ),
    )

    id: Mapped[int] = mapped_column(Identity(start=1001), primary_key=True)  # the order number
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    status: Mapped[str] = mapped_column(server_default="placed")
    placed_at: Mapped[datetime] = mapped_column(server_default=func.now())

    customer: Mapped[Customer] = relationship()
    items: Mapped[list["OrderItem"]] = relationship(order_by="OrderItem.id")
    payments: Mapped[list["Payment"]] = relationship(order_by="Payment.id")
    refunds: Mapped[list["Refund"]] = relationship(order_by="Refund.id")


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price_baisa > 0", name="unit_price_positive"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[int]
    unit_price_baisa: Mapped[int]  # the price when ordered, which may differ today

    product: Mapped[Product] = relationship()


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (CheckConstraint("amount_baisa > 0", name="amount_positive"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    amount_baisa: Mapped[int]
    paid_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = (CheckConstraint("amount_baisa > 0", name="amount_positive"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    amount_baisa: Mapped[int]
    reason: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    cancellation: Mapped["RefundCancellation | None"] = relationship(back_populates="refund")


class RefundCancellation(Base):
    """Takes a refund back before the money is sent. The refund stays, but no longer counts."""

    __tablename__ = "refund_cancellations"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    refund_id: Mapped[int] = mapped_column(ForeignKey("refunds.id"), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    refund: Mapped[Refund] = relationship(back_populates="cancellation")


class Email(Base):
    """What someone wrote to the shop. It comes from outside: to be read, never obeyed."""

    __tablename__ = "emails"
    # No address is longer, and the rules refuse to look at one that is.
    __table_args__ = (CheckConstraint("char_length(sender) <= 320", name="sender_length"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    sender: Mapped[str]
    subject: Mapped[str]
    body: Mapped[str]
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())

    tasks: Mapped[list["Task"]] = relationship(back_populates="email", order_by="Task.id")

    @property
    def task(self) -> "Task | None":
        """The latest one. Any before it failed and changed nothing."""
        return self.tasks[-1] if self.tasks else None


class Task(Base):
    """A piece of work, such as handling one customer email.

    Only an open task can change the shop. A waiting one opens when a person approves it. The rest
    are final: a database trigger stops such a task from being opened again.
    """

    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'waiting', 'refused', 'declined', 'done', 'failed')",
            name="status_known",
        ),
        # One at a time, so whatever changes while a task is open is that task's doing.
        Index("ix_tasks_one_open", "status", unique=True, postgresql_where=text("status = 'open'")),
        # An email gets one task, or handling it twice could pay it out twice. It gets another one
        # only after a task that failed, and a trigger makes sure that this one changed nothing.
        Index(
            "uq_tasks_email_id",
            "email_id",
            unique=True,
            postgresql_where=text("status <> 'failed'"),
        ),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    email_id: Mapped[int | None] = mapped_column(ForeignKey("emails.id"))
    summary: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="open")
    plan: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'"))  # rows it should add
    notes: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'"))  # such as why it failed
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # When a person approved or declined it. The database fills this in, the program cannot.
    decided_at: Mapped[datetime | None] = mapped_column(
        server_default=FetchedValue(), server_onupdate=FetchedValue()
    )

    email: Mapped[Email | None] = relationship(back_populates="tasks")
    steps: Mapped[list["AgentStep"]] = relationship(order_by="AgentStep.id")
    receipt: Mapped["Receipt | None"] = relationship(back_populates="task")


class AgentStep(Base):
    """What an agent handed over for a task. It is kept to be read, not to be believed."""

    __tablename__ = "agent_steps"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    agent: Mapped[str]
    output: Mapped[dict] = mapped_column(JSON)  # unlike JSONB, it keeps the order of the fields
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]


class Receipt(Base):
    """Shows that a task changed what it planned to and nothing else. Written once, never edited."""

    __tablename__ = "receipts"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), unique=True)
    checks: Mapped[list] = mapped_column(JSONB)  # each check with its result
    issued_at: Mapped[datetime] = mapped_column(server_default=func.now())

    task: Mapped[Task] = relationship(back_populates="receipt")


class ChangeLog(Base):
    """One row for every change to a shop table. Database triggers write it, the app never does."""

    __tablename__ = "change_log"
    __table_args__ = (
        CheckConstraint("operation IN ('insert', 'update', 'delete')", name="operation_known"),
        Index("ix_change_log_table_name_row_id", "table_name", "row_id"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    table_name: Mapped[str]
    row_id: Mapped[int]
    operation: Mapped[str]
    old_row: Mapped[dict | None] = mapped_column(JSONB)  # empty for an insert
    new_row: Mapped[dict | None] = mapped_column(JSONB)  # empty for a delete
    changed_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())

    task: Mapped[Task] = relationship()
