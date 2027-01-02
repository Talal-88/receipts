"""A person's answer to a task that waits: yes or no, and nothing in between."""

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from receipts.models import Task


class CannotAnswer(Exception):
    """This task cannot be approved or declined, for a reason that is fit to show."""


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
