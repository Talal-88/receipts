"""Refunds, from a request to a receipt.

Ask for one: python -m receipts.refunds 1042 mariam@example.com "Arrived broken"
"""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from receipts.config import Settings
from receipts.db import make_engine
from receipts.models import Customer, Order, Payment, Refund, Task
from receipts.money import to_baisa
from receipts.report import describe_task
from receipts.rules import REFUND_WINDOW, Decision, OrderFacts, RefundRequest, Verdict, decide
from receipts.tasks import TaskRunning, WorkStopped, record_task, run_task
from receipts.verifier import PlannedRow


class RefundNotAllowed(WorkStopped):
    """The rules refuse this refund, or want a person to approve it first."""

    def __init__(self, decision: Decision) -> None:
        super().__init__("; ".join(decision.reasons))
        self.decision = decision


def order_facts(session: Session, order_id: int) -> OrderFacts | None:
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
            Refund.created_at >= func.now() - REFUND_WINDOW,
        ),
    )


def issue_refund(session: Session, request: RefundRequest, approved: bool = False) -> Refund:
    """Write the refund, or raise RefundNotAllowed.

    The rules are checked here even if they were checked before, because things may have changed
    since. An approval only settles what they would ask a person about, not what they refuse.
    Holding the customer's orders makes refunds to one customer happen one after another.
    """
    customer = select(Order.customer_id).where(Order.id == request.order_id).scalar_subquery()
    session.execute(
        select(Order.id).where(Order.customer_id == customer).order_by(Order.id).with_for_update()
    )
    decision = decide(request, order_facts(session, request.order_id))
    if decision.verdict is Verdict.REFUSE or (decision.verdict is Verdict.ASK and not approved):
        raise RefundNotAllowed(decision)

    refund = Refund(
        order_id=request.order_id, amount_baisa=decision.amount_baisa, reason=request.reason
    )
    session.add(refund)
    session.flush()
    return refund


def planned_rows(requests: Sequence[RefundRequest]) -> list[PlannedRow]:
    """What has to be in the database once these refunds are made."""
    columns = {"order_id", "amount_baisa", "reason"}
    return [
        PlannedRow(table="refunds", values=request.model_dump(include=columns))
        for request in requests
    ]


def planned_requests(session: Session, task: Task) -> list[RefundRequest]:
    """The other way round: what a task's plan asks for, who asked, and when."""
    requests = []
    for row in task.plan:
        if task.email:
            sender, asked_at = task.email.sender, task.email.received_at
        else:
            # Asked for on the command line, where the address was checked at once and not kept.
            sender = session.get_one(Order, row["values"]["order_id"]).customer.email
            asked_at = task.created_at
        requests.append(RefundRequest(customer_email=sender, asked_at=asked_at, **row["values"]))
    return requests


def request_refund(verifier: Engine, worker: Engine, request: RefundRequest) -> int:
    """Turn a request into a task: refused, waiting for a person, or carried out and checked."""
    with Session(verifier) as session:
        decision = decide(request, order_facts(session, request.order_id))

    summary = f"Refund order {request.order_id}"
    if decision.verdict is Verdict.REFUSE:
        return record_task(verifier, summary, status="refused", notes=decision.reasons)

    # The amount is settled now. If the shop changes before the work starts, the work must stop
    # rather than quietly refund a different amount.
    request = request.model_copy(update={"amount_baisa": decision.amount_baisa})
    plan = planned_rows([request])
    if decision.verdict is Verdict.ASK:
        return record_task(verifier, summary, plan, status="waiting", notes=decision.reasons)
    return run_task(verifier, worker, summary, plan, lambda session: issue_refund(session, request))


def main(arguments: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m receipts.refunds", description="Ask for a refund, as a customer would."
    )
    parser.add_argument("order", type=int, help="the order number, such as 1042")
    parser.add_argument("email", help="the address the customer writes from")
    parser.add_argument("reason", help='what went wrong, such as "Arrived broken"')
    parser.add_argument("--amount", help="in OMR, such as 5.000 (default: all that is left)")
    given = parser.parse_args(arguments)
    try:
        request = RefundRequest(
            order_id=given.order,
            customer_email=given.email,
            reason=given.reason,
            asked_at=datetime.now(UTC),
            amount_baisa=None if given.amount is None else to_baisa(given.amount),
        )
    except ValidationError as error:
        parser.error("; ".join(f"{wrong['loc'][0]}: {wrong['msg']}" for wrong in error.errors()))
    except ValueError as error:
        parser.error(str(error))

    settings = settings or Settings()
    verifier = make_engine(settings.verifier_database_url)
    worker = make_engine(settings.database_url)
    try:
        task_id = request_refund(verifier, worker, request)
        with Session(verifier) as session:
            task = session.get_one(Task, task_id)
            print(describe_task(session, task))
            return 1 if task.status == "failed" else 0
    except TaskRunning as error:
        sys.exit(f"{error}. Try again in a moment.")
    except OperationalError as error:
        sys.exit(f"The database cannot be used: {error.orig}")
    finally:
        verifier.dispose()
        worker.dispose()


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")  # customers write in any alphabet
    sys.exit(main())
