"""The inbox: take a customer's email from start to receipt.

See what is there: python -m receipts.inbox
Handle one email: python -m receipts.inbox 6
Try it again if that failed: python -m receipts.inbox 6 --again
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import asdict

from sqlalchemy import Engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from receipts.agents.claude import Claude, ClaudeUnavailable, connect
from receipts.agents.planner import plan_refunds
from receipts.agents.triage import EmailForm, triage
from receipts.agents.worker import Worker
from receipts.command_line import both_logins, show_task, start
from receipts.config import Settings
from receipts.models import AgentStep, ChangeLog, Email, Product, Task
from receipts.plans import Judgement, check_plan, find_orders
from receipts.refunds import planned_rows
from receipts.report import describe_inbox
from receipts.rules import Verdict
from receipts.tasks import WorkStopped, only_run, record_task, run_task

MORE = "The email also asks for something else, which nobody has looked at"


class AlreadyHandled(Exception):
    """An email is not handled twice, or it could be paid out twice."""


def handle_email(
    verifier: Engine, worker: Engine, claude: Claude, email_id: int, again: bool = False
) -> int:
    """Turn an email into a task: refused, waiting for a person, or carried out and checked.

    If Claude cannot be asked while there is no plan yet, nothing is written down. Once there is a
    task, the email is tried again only if that failed without changing anything, and only if this
    is asked for.
    """
    if again:
        with only_run(verifier):
            pass  # this closes a task that a crash left open, so that it can count as failed
    with Session(verifier) as session:
        email = session.get_one(Email, email_id)
        if email.task and not (again and can_try_again(session, email.task)):
            raise AlreadyHandled(
                f"Email {email_id} was already handled. "
                "Only one that failed and changed nothing can be tried again"
            )
        summary = f"Handle email {email_id}{' again' if email.task else ''}"
        products = dict(session.execute(select(Product.sku, Product.name)).all())

    claude = Claude(claude.client, claude.model)  # a new one, which only knows about this email
    form = None
    try:
        form = triage(claude, email.subject, email.body, products)
        judgement = judge(verifier, claude, email, form)
    except ClaudeUnavailable:
        raise
    except WorkStopped as stopped:
        judgement = Judgement(Verdict.ASK, reasons=(str(stopped),))

    plan = planned_rows(judgement.refunds)
    notes = list(judgement.reasons)
    if form and form.wants == "a refund" and form.asks_for_more:
        notes.append(MORE)
    try:
        if judgement.verdict is Verdict.ALLOW:
            agent = Worker(claude, judgement.refunds)
            task_id = run_task(verifier, worker, summary, plan, agent, notes, email_id)
            calls = [asdict(call) for call in agent.calls]
            claude.steps["worker"].output = {"calls": calls, "claim": agent.claim}
        else:
            status = "refused" if judgement.verdict is Verdict.REFUSE else "waiting"
            task_id = record_task(verifier, summary, plan, status, notes, email_id)
    except IntegrityError as error:
        if error.orig.diag.constraint_name != "uq_tasks_email_id":
            raise
        raise AlreadyHandled(f"Email {email_id} was handled by another run just now") from error

    with Session(verifier) as session, session.begin():
        session.add_all(
            AgentStep(task_id=task_id, agent=agent, **asdict(step))
            for agent, step in claude.steps.items()
        )
    return task_id


def can_try_again(session: Session, task: Task) -> bool:
    changes = select(ChangeLog.id).where(ChangeLog.task_id == task.id).limit(1)
    return task.status == "failed" and session.scalar(changes) is None


def judge(verifier: Engine, claude: Claude, email: Email, form: EmailForm) -> Judgement:
    """Decide what may happen. Only the plan comes from a model, and it is checked before use."""
    if form.wants != "a refund":
        return Judgement(Verdict.ASK, reasons=("The email does not ask for a refund",))
    with Session(verifier) as session:
        search = find_orders(session, email.sender, form, email.received_at)
    if not search.orders:
        verdict = Verdict.ASK if search.unclear else Verdict.REFUSE
        return Judgement(verdict, reasons=(*search.refused, *search.unclear))
    plan = plan_refunds(claude, form, search.orders)
    return check_plan(plan, search, form, email.sender, email.received_at)


def main(
    arguments: Sequence[str] | None = None,
    settings: Settings | None = None,
    claude: Claude | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m receipts.inbox", description="Handle the emails that customers sent."
    )
    parser.add_argument("email", type=int, nargs="?", help="its number (default: list them all)")
    parser.add_argument(
        "--again", action="store_true", help="try one again that failed and changed nothing"
    )
    given = parser.parse_args(arguments)
    if given.again and given.email is None:
        parser.error("--again needs the number of an email")

    with both_logins(settings) as (verifier, worker):
        with Session(verifier) as session:
            inbox = {email.id: email for email in session.scalars(select(Email).order_by(Email.id))}
            if given.email is None:
                print(describe_inbox(session, inbox.values()))
                return 0
            if given.email not in inbox:
                sys.exit(f"There is no email {given.email}. Leave out the number to see them all.")
            handled = inbox[given.email].task
        if handled and not given.again:
            print(f"Email {given.email} was handled before. This is how it ended.\n")
            task_id = handled.id
        else:
            try:
                claude = claude or connect(settings or Settings())
                task_id = handle_email(verifier, worker, claude, given.email, given.again)
            except ClaudeUnavailable as error:
                sys.exit(f"{error}. Nothing was changed, so the email can be tried again.")
            except AlreadyHandled as error:
                sys.exit(f"{error}.")
        code = show_task(verifier, task_id)
        with Session(verifier) as session:
            if can_try_again(session, session.get_one(Task, task_id)):
                print("\nNothing was changed, so this email can be tried again with --again")
        return code


if __name__ == "__main__":
    start(main)
