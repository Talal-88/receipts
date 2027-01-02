"""Running a task: write down the plan, let the work happen, then look at what really changed.

Two database logins take part. The worker's can change the shop but not touch tasks or receipts.
The verifier's is the other way round, so whoever does the work cannot declare it done.
"""

import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from receipts.models import ChangeLog, Receipt, RefundCancellation, Task
from receipts.verifier import Check, PlannedRow, check_task

log = logging.getLogger(__name__)

RUN_LOCK = 1  # names the database lock that a run holds; any fixed number will do


class TaskRunning(Exception):
    """Another task is being worked on, and there is only ever one at a time."""


class WorkStopped(Exception):
    """Raised by the work to give up, with a reason that is fit to show."""


def use_task(session: Session, task_id: int) -> None:
    """Log this transaction's changes under a task. Has no effect after the transaction ends."""
    session.execute(select(func.set_config("receipts.task_id", str(task_id), True)))


def run_task(
    verifier: Engine,
    worker: Engine,
    summary: str,
    plan: Sequence[PlannedRow],
    work: Callable[[Session], object],
    notes: Sequence[str] = (),
    email_id: int | None = None,
) -> int:
    """Open a task and carry it out."""
    with only_run(verifier):
        task_id = record_task(verifier, summary, plan, notes=notes, email_id=email_id)
        carry_out(verifier, worker, task_id, work)
        return task_id


@contextmanager
def only_run(verifier: Engine) -> Iterator[None]:
    """Keep every other run out. Postgres lets go of the lock when this ends, crash or not."""
    with verifier.begin() as running:
        if not running.scalar(select(func.pg_try_advisory_xact_lock(RUN_LOCK))):
            raise TaskRunning("Another task is still running")
        close_leftover(verifier)
        yield


def carry_out(
    verifier: Engine, worker: Engine, task_id: int, work: Callable[[Session], object]
) -> None:
    """Do the work of an open task in one transaction, then judge it by what is in the database.

    What the work returns is ignored. It is checked before it is saved, so that anything that was
    not planned is undone, and once more afterwards with the other login, which has the last word.
    """
    problem = None
    try:
        with Session(worker) as session, session.begin():
            plan = plan_of(session.get_one(Task, task_id))
            use_task(session, task_id)
            work(session)
            if problems := failures(check_task(session, task_id, plan)):
                raise WorkStopped("; ".join(problems))
    except WorkStopped as stopped:
        problem = str(stopped)
    except Exception as error:
        # The full error can quote what a customer wrote, so it stays in the program's log.
        log.exception("Task %s stopped early", task_id)
        problem = type(error).__name__
    close_task(verifier, task_id, problem)


def record_task(
    verifier: Engine,
    summary: str,
    plan: Sequence[PlannedRow] = (),
    status: str = "open",
    notes: Sequence[str] = (),
    email_id: int | None = None,
) -> int:
    """Write a task down with its plan, which neither login can change afterwards."""
    with Session(verifier) as session, session.begin():
        task = Task(
            summary=summary,
            plan=[row.model_dump() for row in plan],
            status=status,
            notes=list(notes),
            email_id=email_id,
        )
        session.add(task)
        session.flush()
        return task.id


def close_task(verifier: Engine, task_id: int, problem: str | None = None) -> None:
    """Check an open task, then close it: done with a receipt, or failed with the reasons."""
    with Session(verifier) as session, session.begin():
        # Waits for any change still being made under this task, and keeps new ones out.
        task = session.get_one(Task, task_id, with_for_update=True)
        if task.status != "open":
            return
        checks = check_task(session, task_id, plan_of(task))
        problems = failures(checks)
        task.status = "failed" if problems else "done"
        if task.status == "done":
            session.add(Receipt(task_id=task_id, checks=[check.model_dump() for check in checks]))
        if problem and problem not in problems:
            problems.append(f"The work stopped early: {problem}")
        task.notes = [*task.notes, *problems]


def plan_of(task: Task) -> list[PlannedRow]:
    return [PlannedRow.model_validate(row) for row in task.plan]


def undone_by(session: Session, task_id: int) -> int | None:
    """The task that took back what this one refunded, if there is one. The change log knows."""
    made = select(ChangeLog.row_id).where(
        ChangeLog.task_id == task_id,
        ChangeLog.table_name == "refunds",
        ChangeLog.operation == "insert",
    )
    return session.scalar(
        select(ChangeLog.task_id)
        .join(RefundCancellation, RefundCancellation.id == ChangeLog.row_id)
        .where(
            ChangeLog.table_name == "refund_cancellations", RefundCancellation.refund_id.in_(made)
        )
        .order_by(ChangeLog.id.desc())
        .limit(1)
    )


def failures(checks: Sequence[Check]) -> list[str]:
    return [f"{check.name}: {check.detail}" for check in checks if not check.passed]


def close_leftover(verifier: Engine) -> None:
    """A task still open when a run begins was cut off by a crash, so find out how far it got."""
    with Session(verifier) as session:
        task_id = session.scalar(select(Task.id).where(Task.status == "open"))
    if task_id is not None:
        close_task(verifier, task_id, problem="The run was interrupted")
