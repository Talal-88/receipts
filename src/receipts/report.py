"""A task as plain text, for the command line."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from receipts.models import ChangeLog, Task

OUTCOMES = {
    "open": "Not finished",
    "waiting": "Waiting for approval",
    "refused": "Refused",
    "done": "Done",
    "failed": "Failed",
}


def describe_task(session: Session, task: Task) -> str:
    """Say how a task ended, what the change log has for it, and what its receipt says."""
    lines = [f"Task {task.id}: {task.summary}", OUTCOMES[task.status]]
    lines += [f"  {note}" for note in task.notes]
    entries = session.scalars(
        select(ChangeLog).where(ChangeLog.task_id == task.id).order_by(ChangeLog.id)
    ).all()
    if entries:
        lines += ["", "What changed"]
        lines += [
            f"  {entry.operation} in {entry.table_name}, row {entry.row_id}: {columns(entry)}"
            for entry in entries
        ]
    if task.receipt:
        lines += ["", f"Receipt, issued {task.receipt.issued_at.astimezone():%Y-%m-%d %H:%M}"]
        lines += [f"  [x] {check['name']}: {check['detail']}" for check in task.receipt.checks]
    return "\n".join(lines)


def columns(entry: ChangeLog) -> str:
    row = entry.new_row or entry.old_row
    return ", ".join(
        f"{name} {row[name]}" for name in sorted(row) if name not in ("id", "created_at")
    )
