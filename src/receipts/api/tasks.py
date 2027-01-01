"""Reading a task: what it was meant to do, what it changed, and its receipt."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from receipts.api.common import Change, DatabaseSession, RowNumber, logged_changes
from receipts.models import ChangeLog, Task
from receipts.verifier import Check, PlannedRow

router = APIRouter(prefix="/api/tasks")


class ReceiptDetail(BaseModel):
    issued_at: datetime
    checks: list[Check]


class TaskDetail(BaseModel):
    id: int
    summary: str
    status: Literal["open", "waiting", "refused", "done", "failed"]
    created_at: datetime
    plan: list[PlannedRow]
    notes: list[str]  # such as why it failed
    receipt: ReceiptDetail | None
    changes: list[Change]


@router.get("/{task_id}", responses={404: {"description": "No such task"}})
def show_task(task_id: RowNumber, session: DatabaseSession) -> TaskDetail:
    task = session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"There is no task {task_id}")
    receipt = task.receipt
    return TaskDetail(
        id=task.id,
        summary=task.summary,
        status=task.status,
        created_at=task.created_at,
        plan=task.plan,
        notes=task.notes,
        receipt=receipt and ReceiptDetail(issued_at=receipt.issued_at, checks=receipt.checks),
        changes=logged_changes(session, ChangeLog.task_id == task_id),
    )
