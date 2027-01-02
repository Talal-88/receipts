"""A person's answer to a task that waits: yes or no, and nothing in between.

See what waits: python -m receipts.approvals
Look at one of them: python -m receipts.approvals 3
Answer it: python -m receipts.approvals 3 approve (or decline)
"""

import argparse
import sys
from collections.abc import Sequence

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from receipts.command_line import both_logins, number, show_task, start
from receipts.config import Settings
from receipts.models import Task
from receipts.refunds import issue_refund, order_facts, planned_requests
from receipts.report import describe_waiting
from receipts.rules import decide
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


def news(session: Session, task: Task) -> list[str]:
    """What the rules say about a waiting plan by now and did not say when it was made."""
    reasons = [
        reason
        for request in planned_requests(session, task)
        for reason in decide(request, order_facts(session, request.order_id)).reasons
    ]
    return [reason for reason in reasons if reason not in task.notes]


def main(arguments: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m receipts.approvals", description="Approve or decline what waits for you."
    )
    parser.add_argument("task", type=number, nargs="?", help="its number (default: list them all)")
    parser.add_argument(
        "answer", choices=["approve", "decline"], nargs="?", help="leave it out to have a look"
    )
    given = parser.parse_args(arguments)

    with both_logins(settings) as (verifier, worker):
        with Session(verifier) as session:
            if given.task is None:
                waiting = select(Task).where(Task.status == "waiting").order_by(Task.id)
                print(describe_waiting(session.scalars(waiting)))
                return 0
            if session.get(Task, given.task) is None:
                sys.exit(f"There is no task {given.task}. Leave out the number to see what waits.")
        try:
            if given.answer == "approve":
                approve(verifier, worker, given.task)
            elif given.answer == "decline":
                decline(verifier, given.task)
        except CannotAnswer as error:
            sys.exit(f"{error}.")
        code = show_task(verifier, given.task)
        with Session(verifier) as session:
            task = session.get_one(Task, given.task)
            if task.status == "waiting" and (changed := news(session, task)):
                print("\nWhat the rules say by now", *changed, sep="\n  ")
        return code


if __name__ == "__main__":
    start(main)
