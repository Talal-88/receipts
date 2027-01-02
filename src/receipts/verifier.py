"""Checks what a task really changed against what it was meant to change.

Plain code that reads the database for itself. It never asks whoever did the work.
"""

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import bindparam, func, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from receipts.models import Base, ChangeLog, Payment, Refund
from receipts.money import omr


class PlannedRow(BaseModel):
    """A row the task is meant to add. Nothing that is not planned may change."""

    model_config = ConfigDict(frozen=True)

    table: Literal["refunds", "refund_cancellations"]
    values: dict[str, int | str]  # what these columns must hold


class Check(BaseModel):
    name: str
    passed: bool
    detail: str


def check_task(session: Session, task_id: int, plan: Sequence[PlannedRow]) -> list[Check]:
    """Run every check, including the ones after a failure, so the whole picture is there."""
    entries = session.scalars(
        select(ChangeLog).where(ChangeLog.task_id == task_id).order_by(ChangeLog.id)
    ).all()
    missing, unplanned = compare(plan, entries)
    if not plan:
        missing = ["nothing was planned"]  # or doing nothing would earn a receipt
    latest = {(entry.table_name, entry.row_id): entry for entry in entries}.values()
    totals = refund_totals(session, entries)
    return [
        check("Every planned change was made", missing, f"{len(plan)} of {len(plan)}"),
        check("Nothing else was changed", unplanned, f"{len(entries)} logged, {len(plan)} planned"),
        check(
            "The shop matches the change log",
            [
                f"{entry.table_name} row {entry.row_id} is not what was logged"
                for entry in latest
                if not row_is_as_logged(session, entry)
            ],
            f"rows compared: {len(latest)}",
        ),
        check(
            "No order got back more than was paid",
            [refunded_of(order, *sums) for order, sums in totals.items() if sums[0] > sums[1]],
            "; ".join(refunded_of(order, *sums) for order, sums in totals.items()) or "no refunds",
        ),
    ]


def check(name: str, problems: list[str], detail: str) -> Check:
    return Check(name=name, passed=not problems, detail="; ".join(problems) or detail)


def refunded_of(order_id: int, refunded: int, paid: int) -> str:
    return f"order {order_id}: {omr(refunded)} of {omr(paid)}"


def compare(
    plan: Sequence[PlannedRow], entries: Sequence[ChangeLog]
) -> tuple[list[str], list[str]]:
    """Pair each planned row with one logged change. Whatever is left over is a problem."""
    missing = []
    left = list(entries)
    for planned in plan:
        match = next((entry for entry in left if fulfils(entry, planned)), None)
        if match is None:
            wanted = ", ".join(
                f"{column} {value}" for column, value in sorted(planned.values.items())
            )
            missing.append(f"no new row in {planned.table} with {wanted}")
        else:
            left.remove(match)
    return missing, [f"{e.operation} in {e.table_name}, row {e.row_id}" for e in left]


def fulfils(entry: ChangeLog, planned: PlannedRow) -> bool:
    return (
        entry.operation == "insert"
        and entry.table_name == planned.table
        and all(entry.new_row.get(column) == value for column, value in planned.values.items())
    )


def row_is_as_logged(session: Session, entry: ChangeLog) -> bool:
    """Look at the row itself, in case something changed it without leaving an entry."""
    table = Base.metadata.tables[entry.table_name].name  # one of ours, so safe to put in SQL
    if entry.new_row is None:
        gone = text(f"SELECT NOT EXISTS (SELECT FROM {table} WHERE id = :id)")
        return session.scalar(gone, {"id": entry.row_id})
    same = text(
        f"SELECT EXISTS (SELECT FROM {table} t WHERE t.id = :id "
        f"AND t IS NOT DISTINCT FROM jsonb_populate_record(NULL::{table}, :logged))"
    ).bindparams(bindparam("logged", type_=JSONB))
    return session.scalar(same, {"id": entry.row_id, "logged": entry.new_row})


def refund_totals(session: Session, entries: Sequence[ChangeLog]) -> dict[int, tuple[int, int]]:
    """Refunded and paid, in total, for each order with a refund this task made or cancelled."""
    added = [(entry.table_name, entry.new_row) for entry in entries if entry.new_row]
    orders = {row["order_id"] for table, row in added if table == "refunds"}
    cancelled = [row["refund_id"] for table, row in added if table == "refund_cancellations"]
    orders.update(session.scalars(select(Refund.order_id).where(Refund.id.in_(cancelled))))

    def total(model, *conditions) -> int:
        amounts = select(func.coalesce(func.sum(model.amount_baisa), 0))
        return int(session.scalar(amounts.where(*conditions)))

    still_stands = ~Refund.cancellation.has()
    return {
        order: (
            total(Refund, still_stands, Refund.order_id == order),
            total(Payment, Payment.order_id == order),
        )
        for order in sorted(orders)
    }
