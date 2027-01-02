"""Taking back what a task refunded. That is a task of its own, with its own receipt.

Undo a task: python -m receipts.undo 5
"""

import argparse
import sys
from collections.abc import Sequence
from datetime import timedelta

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from receipts.command_line import both_logins, number, show_task, start
from receipts.config import Settings
from receipts.models import ChangeLog, Refund, RefundCancellation, Task
from receipts.tasks import carry_out, only_run, record_task, undone_by
from receipts.verifier import PlannedRow

UNDO_WINDOW = timedelta(hours=24)  # the database does not allow more either


class CannotUndo(Exception):
    """This task cannot be undone, for a reason that is fit to show."""


def undo_task(verifier: Engine, worker: Engine, task_id: int) -> int:
    """Cancel every refund that a task made, or none of them. Returns the number of the undo."""
    with only_run(verifier):
        with Session(verifier) as session:
            refunds = refunds_to_cancel(session, task_id)
        plan = [
            PlannedRow(table="refund_cancellations", values={"refund_id": refund})
            for refund in refunds
        ]

        def work(session: Session) -> None:
            session.add_all(RefundCancellation(refund_id=refund) for refund in refunds)

        undo = record_task(verifier, f"Undo task {task_id}", plan)
        carry_out(verifier, worker, undo, work)
        return undo


def refunds_to_cancel(session: Session, task_id: int) -> list[int]:
    """The refunds that a task made, if it did nothing else and they can still be taken back."""
    changes = session.scalars(
        select(ChangeLog).where(ChangeLog.task_id == task_id).order_by(ChangeLog.id)
    ).all()
    if not changes:
        raise CannotUndo(f"Task {task_id} changed nothing, so there is nothing to undo")
    if any((change.table_name, change.operation) != ("refunds", "insert") for change in changes):
        raise CannotUndo(f"Only refunds can be undone, and task {task_id} changed something else")
    if undo := undone_by(session, task_id):
        raise CannotUndo(f"Task {task_id} was undone before, by task {undo}")
    refunds = [change.row_id for change in changes]
    too_old = Refund.created_at < func.now() - UNDO_WINDOW
    if session.scalars(select(Refund.id).where(Refund.id.in_(refunds), too_old)).all():
        hours = UNDO_WINDOW // timedelta(hours=1)
        raise CannotUndo(f"Task {task_id} is over {hours} hours old, so the money counts as sent")
    return refunds


def main(arguments: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m receipts.undo", description="Take back what a task refunded."
    )
    parser.add_argument("task", type=number, help="its number")
    given = parser.parse_args(arguments)

    with both_logins(settings) as (verifier, worker):
        with Session(verifier) as session:
            if session.get(Task, given.task) is None:
                sys.exit(f"There is no task {given.task}.")
        try:
            return show_task(verifier, undo_task(verifier, worker, given.task))
        except CannotUndo as error:
            sys.exit(f"{error}.")


if __name__ == "__main__":
    start(main)
