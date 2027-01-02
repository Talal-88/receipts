"""Reading a task: what it is about, what the agents did, what it changed, and its receipt."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from receipts.api.common import Change, DatabaseSession, RowNumber, logged_changes
from receipts.models import ChangeLog, Task
from receipts.tasks import undone_by
from receipts.verifier import Check, PlannedRow

router = APIRouter(prefix="/api/tasks")


class EmailDetail(BaseModel):
    """Written by a stranger: to be shown as plain text and nothing else."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    sender: str
    subject: str
    body: str
    received_at: datetime


class AgentStepDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    agent: str
    output: dict  # empty if its answer could not be used
    input_tokens: int
    output_tokens: int


class ReceiptDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    issued_at: datetime
    checks: list[Check]


class TaskDetail(BaseModel):
    id: int
    summary: str
    status: Literal["open", "waiting", "refused", "declined", "done", "failed"]
    created_at: datetime
    decided_at: datetime | None  # when a person approved or declined it
    undone_by: int | None  # the task that took its refunds back
    email: EmailDetail | None
    agents: list[AgentStepDetail]
    plan: list[PlannedRow]
    notes: list[str]  # such as why it failed
    receipt: ReceiptDetail | None
    changes: list[Change]


@router.get("/{task_id}", responses={404: {"description": "No such task"}})
def show_task(task_id: RowNumber, session: DatabaseSession) -> TaskDetail:
    task = session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"There is no task {task_id}")
    return TaskDetail(
        id=task.id,
        summary=task.summary,
        status=task.status,
        created_at=task.created_at,
        decided_at=task.decided_at,
        undone_by=undone_by(session, task_id),
        email=task.email,
        agents=task.steps,
        plan=task.plan,
        notes=task.notes,
        receipt=task.receipt,
        changes=logged_changes(session, ChangeLog.task_id == task_id),
    )
