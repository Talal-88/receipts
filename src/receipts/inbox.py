"""The inbox: take a customer's email from start to receipt.

See what is there: python -m receipts.inbox
Handle one email: python -m receipts.inbox 6
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime

from sqlalchemy import Engine, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from receipts.agents.claude import Claude, ClaudeUnavailable, connect
from receipts.agents.planner import plan_refunds
from receipts.agents.triage import EmailForm, triage
from receipts.agents.worker import Worker
from receipts.config import Settings
from receipts.db import make_engine
from receipts.models import AgentStep, Email, Product
from receipts.plans import Judgement, check_plan, find_orders
from receipts.refunds import planned_rows
from receipts.report import describe_email, describe_inbox, describe_task
from receipts.rules import Verdict
from receipts.tasks import TaskRunning, WorkStopped, record_task, run_task

MORE = "The email also asks for something else, which nobody has looked at"


class AlreadyHandled(Exception):
    """An email gets one task only, or handling it twice could pay it out twice."""


def handle_email(verifier: Engine, worker: Engine, claude: Claude, email_id: int) -> int:
    """Turn an email into a task: refused, waiting for a person, or carried out and checked.

    If Claude cannot be asked while there is no plan yet, nothing is written down, so the email can
    be tried again.
    """
    with Session(verifier) as session:
        email = session.get_one(Email, email_id)
        if email.task:
            raise AlreadyHandled(f"Email {email_id} was already handled")
        products = dict(session.execute(select(Product.sku, Product.name)).all())

    claude = Claude(claude.client, claude.model)  # a new one, which only knows about this email
    form = None
    try:
        form = triage(claude, email.subject, email.body, products)
        judgement = judge(verifier, claude, email.sender, form)
    except ClaudeUnavailable:
        raise
    except WorkStopped as stopped:
        judgement = Judgement(Verdict.ASK, reasons=(str(stopped),))

    summary, plan = f"Handle email {email_id}", planned_rows(judgement.refunds)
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
        if "uq_tasks_email_id" not in str(error.orig):
            raise
        raise AlreadyHandled(f"Email {email_id} was handled by another run just now") from error

    with Session(verifier) as session, session.begin():
        session.add_all(
            AgentStep(task_id=task_id, agent=agent, **asdict(step))
            for agent, step in claude.steps.items()
        )
    return task_id


def judge(verifier: Engine, claude: Claude, sender: str, form: EmailForm) -> Judgement:
    """Decide what may happen. Only the plan comes from a model, and it is checked before use."""
    if form.wants != "a refund":
        return Judgement(Verdict.ASK, reasons=("The email does not ask for a refund",))
    now = datetime.now(UTC)
    with Session(verifier) as session:
        search = find_orders(session, sender, form, now)
    if not search.orders:
        verdict = Verdict.ASK if search.unclear else Verdict.REFUSE
        return Judgement(verdict, reasons=(*search.refused, *search.unclear))
    plan = plan_refunds(claude, form, search.orders)
    return check_plan(plan, search, form, sender, now)


def main(
    arguments: Sequence[str] | None = None,
    settings: Settings | None = None,
    claude: Claude | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m receipts.inbox", description="Handle the emails that customers sent."
    )
    parser.add_argument("email", type=int, nargs="?", help="its number (default: list them all)")
    given = parser.parse_args(arguments)

    settings = settings or Settings()
    verifier = make_engine(settings.verifier_database_url)
    worker = make_engine(settings.database_url)
    try:
        with Session(verifier) as session:
            inbox = {email.id: email for email in session.scalars(select(Email).order_by(Email.id))}
            if given.email is None:
                print(describe_inbox(inbox.values()))
                return 0
            if given.email not in inbox:
                sys.exit(f"There is no email {given.email}. Leave out the number to see them all.")
            handled = inbox[given.email].task is not None
        if handled:
            print(f"Email {given.email} was handled before. This is how it ended.\n")
        else:
            handle_email(verifier, worker, claude or connect(settings), given.email)
        with Session(verifier) as session:
            email = session.get_one(Email, given.email)
            print(f"{describe_email(email)}\n\n{describe_task(session, email.task)}")
            return 1 if email.task.status == "failed" else 0
    except ClaudeUnavailable as error:
        sys.exit(f"{error}. Nothing was changed, so the email can be tried again.")
    except TaskRunning as error:
        sys.exit(f"{error}. Try again in a moment.")
    except AlreadyHandled as error:
        sys.exit(f"{error}.")
    except OperationalError as error:
        sys.exit(f"The database cannot be used: {error.orig}")
    finally:
        verifier.dispose()
        worker.dispose()


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")  # customers write in any alphabet
    sys.exit(main())
