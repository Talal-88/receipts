"""Reading a task, answering one that waits for a person, and undoing one."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from receipts.api.common import BothLogins, Change, DatabaseSession, RowNumber, logged_changes
from receipts.approvals import approve, decline
from receipts.models import ChangeLog, Task
from receipts.tasks import undone_by
from receipts.undo import undo_task
from receipts.verifier import Check, PlannedRow

router = APIRouter(prefix="/api/tasks", responses={404: {"description": "No such task"}})
NOT_POSSIBLE = {409: {"description": "Not possible for this task, or not now. It says why."}}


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


def known_task(task_id: RowNumber, session: DatabaseSession) -> int:
    if session.scalar(select(Task.id).where(Task.id == task_id)) is None:
        raise HTTPException(status_code=404, detail=f"There is no task {task_id}")
    return task_id


KnownTask = Annotated[int, Depends(known_task)]


@router.get("/{task_id}")
def show_task(task_id: KnownTask, session: DatabaseSession) -> TaskDetail:
    return in_detail(session, task_id)


@router.post("/{task_id}/approve", responses=NOT_POSSIBLE)
def approve_task(task_id: KnownTask, logins: BothLogins, session: DatabaseSession) -> TaskDetail:
    """Say yes to a waiting task. Its plan is carried out at once, which can still fail."""
    approve(*logins, task_id)
    return in_detail(session, task_id)


@router.post("/{task_id}/decline", responses=NOT_POSSIBLE)
def decline_task(task_id: KnownTask, logins: BothLogins, session: DatabaseSession) -> TaskDetail:
    """Say no to a waiting task. Nothing is changed."""
    verifier, _ = logins
    decline(verifier, task_id)
    return in_detail(session, task_id)


@router.post("/{task_id}/undo", status_code=201, responses=NOT_POSSIBLE)
def undo(task_id: KnownTask, logins: BothLogins, session: DatabaseSession) -> TaskDetail:
    """Take back what a task refunded. This returns the undo, which is a task of its own."""
    return in_detail(session, undo_task(*logins, task_id))


def in_detail(session: Session, task_id: int) -> TaskDetail:
    task = session.get_one(Task, task_id)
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
