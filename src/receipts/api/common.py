"""What the endpoints share: the database, row numbers and entries from the change log."""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Literal

from fastapi import Depends, Path, Request
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Engine, select
from sqlalchemy.orm import Session, joinedload

from receipts.models import ChangeLog

# Anything outside what an id column can hold is refused before it reaches the database.
RowNumber = Annotated[int, Path(ge=1, le=2**63 - 1)]


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.worker) as session:
        yield session


def get_logins(request: Request) -> tuple[Engine, Engine]:
    return request.app.state.verifier, request.app.state.worker


DatabaseSession = Annotated[Session, Depends(get_session)]
BothLogins = Annotated[tuple[Engine, Engine], Depends(get_logins)]  # to run a task


class Change(BaseModel):
    task_id: int
    task: str
    table: str
    row_id: int
    operation: Literal["insert", "update", "delete"]
    before: dict | None
    after: dict | None
    changed_at: datetime


def logged_changes(session: Session, condition: ColumnElement[bool]) -> list[Change]:
    """Entries from the change log, oldest first."""
    entries = session.scalars(
        select(ChangeLog)
        .options(joinedload(ChangeLog.task))
        .where(condition)
        .order_by(ChangeLog.id)
    )
    return [
        Change(
            task_id=entry.task_id,
            task=entry.task.summary,
            table=entry.table_name,
            row_id=entry.row_id,
            operation=entry.operation,
            before=entry.old_row,
            after=entry.new_row,
            changed_at=entry.changed_at,
        )
        for entry in entries
    ]
