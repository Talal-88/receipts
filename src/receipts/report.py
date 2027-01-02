"""Emails and tasks as plain text, for the command line."""

import json
from collections.abc import Iterable
from datetime import datetime
from textwrap import wrap

from sqlalchemy import select
from sqlalchemy.orm import Session

from receipts.models import AgentStep, ChangeLog, Email, Task
from receipts.text import visible

OUTCOMES = {
    "open": "Not finished",
    "waiting": "Waiting for approval",
    "refused": "Refused",
    "declined": "Declined",
    "done": "Done",
    "failed": "Failed",
}


def describe_inbox(emails: Iterable[Email]) -> str:
    lines = [
        f"{email.id:>3}  {outcome(email.task) if email.task else 'New':<20}  {title(email)}"
        for email in emails
    ]
    return "\n".join(lines) or "The inbox is empty"


def describe_email(email: Email) -> str:
    """Show an email. Every line of it is marked, so it cannot pass for something we say."""
    lines = [part for line in visible(email.body).split("\n") for part in wrap(line, 90) or [""]]
    return "\n".join([f"Email {email.id} from {title(email)}", *(f"> {line}" for line in lines)])


def title(email: Email) -> str:
    return f"{one_line(email.sender)}: {one_line(email.subject)}"


def one_line(text: str) -> str:
    return " ".join(visible(text).split())


def describe_task(session: Session, task: Task) -> str:
    """Say how a task ended, what the change log has for it, and what its receipt says."""
    lines = [f"Task {task.id}: {task.summary}", outcome(task)]
    if task.decided_at:
        answer = "Declined" if task.status == "declined" else "Approved"
        lines.append(f"  {answer} by a person on {to_the_minute(task.decided_at)}")
    lines += [f"  {note}" for note in task.notes]
    if task.status == "waiting" and task.plan:
        lines += ["", "What is planned"]
        lines += [f"  insert in {row['table']}: {columns(row['values'])}" for row in task.plan]
    if task.steps:
        lines += ["", "What the agents did"]
        lines += [line for step in task.steps for line in describe_step(step)]
    entries = session.scalars(
        select(ChangeLog).where(ChangeLog.task_id == task.id).order_by(ChangeLog.id)
    ).all()
    if entries:
        lines += ["", "What changed"]
        lines += [
            f"  {entry.operation} in {entry.table_name}, row {entry.row_id}: "
            f"{columns(entry.new_row or entry.old_row)}"
            for entry in entries
        ]
    if task.receipt:
        lines += ["", f"Receipt, issued {to_the_minute(task.receipt.issued_at)}"]
        lines += [f"  [x] {check['name']}: {check['detail']}" for check in task.receipt.checks]
    return "\n".join(lines)


def outcome(task: Task) -> str:
    if task.status == "waiting" and not task.plan:
        return "Needs a person"  # there is nothing to approve
    return OUTCOMES[task.status]


def to_the_minute(moment: datetime) -> str:
    return f"{moment.astimezone():%Y-%m-%d %H:%M}"


def describe_step(step: AgentStep) -> list[str]:
    output = dict(step.output)
    lines = [
        one_line(f"{call['tool']} {call['given']}: {call['answer']}")
        for call in output.pop("calls", [])
    ]
    lines += [f"{name}: {json.dumps(value)}" for name, value in output.items()]
    tokens = f"{step.input_tokens} tokens in, {step.output_tokens} out"
    return [f"  {step.agent} ({tokens})", *(f"    {line}" for line in lines)]


def columns(row: dict) -> str:
    return ", ".join(
        f"{name} {row[name]}" for name in sorted(row) if name not in ("id", "created_at")
    )
