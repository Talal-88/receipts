"""Changes to the shop are made as part of a task, so every log entry says why it happened."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session


def use_task(session: Session, task_id: int) -> None:
    """Log this transaction's changes under a task. Has no effect after the transaction ends."""
    session.execute(select(func.set_config("receipts.task_id", str(task_id), True)))
