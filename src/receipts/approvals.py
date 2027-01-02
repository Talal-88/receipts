"""A person's answer to a task that waits: yes or no, and nothing in between."""

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from receipts.models import Task
from receipts.refunds import issue_refund, planned_requests
from receipts.tasks import carry_out, only_run


class CannotAnswer(Exception):
    """This task cannot be approved or declined, for a reason that is fit to show."""


def approve(verifier: Engine, worker: Engine, task_id: int) -> None:
    """Say yes, and carry out exactly the plan that was waiting.

    No agent takes part, because nothing is left to decide. The refund rules are checked once more,
    as the shop may have changed since.
    """
    with only_run(verifier):
        with Session(verifier) as session, session.begin():
            task = waiting_task(session, task_id)
            if not task.plan:
                raise CannotAnswer(f"Task {task_id} has no plan, so there is nothing to approve")
            requests = planned_requests(session, task)
            task.status = "open"

        def work(session: Session) -> None:
            for request in requests:
                issue_refund(session, request, approved=True)

        carry_out(verifier, worker, task_id, work)


def decline(verifier: Engine, task_id: int) -> None:
    """Say no. The task is over, and the shop stays as it is."""
    with Session(verifier) as session, session.begin():
        waiting_task(session, task_id).status = "declined"


def waiting_task(session: Session, task_id: int) -> Task:
    """Hold the task while it is answered, so that two answers at once cannot both count."""
    task = session.get_one(Task, task_id, with_for_update=True)
    if task.status != "waiting":
        raise CannotAnswer(f"Task {task_id} is not waiting for an answer, it is {task.status}")
    return task
