"""A task that is over stays over, so what was checked about it stays true."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from receipts.models import ChangeLog, Refund, Task
from receipts.tasks import use_task


def set_status(engine, task_id: int, status: str) -> None:
    with Session(engine) as session, session.begin():
        session.get_one(Task, task_id).status = status


def refund_under(app_engine, task_id: int) -> None:
    with Session(app_engine) as session, session.begin():
        use_task(session, task_id)
        session.add(Refund(order_id=1042, amount_baisa=14_900, reason="Broken"))


@pytest.mark.parametrize("status", ["waiting", "refused", "done", "failed"])
def test_only_an_open_task_can_change_the_shop(shop, app_engine, task_id, status):
    set_status(shop, task_id, status)

    with pytest.raises(DBAPIError, match=f"cannot change refunds for task 2, which is {status}"):
        refund_under(app_engine, task_id)


def test_a_change_cannot_be_booked_on_a_task_that_does_not_exist(shop, app_engine):
    with pytest.raises(DBAPIError, match="cannot change refunds for task 99, which is missing"):
        refund_under(app_engine, 99)


@pytest.mark.parametrize("status", ["refused", "done", "failed"])
def test_a_task_that_is_over_cannot_be_opened_again(engine, task_id, status):
    set_status(engine, task_id, status)

    with pytest.raises(IntegrityError, match=f"task 1 is already {status}"):
        set_status(engine, task_id, "open")


def test_a_waiting_task_can_be_opened_once_it_is_approved(engine, task_id):
    set_status(engine, task_id, "waiting")
    set_status(engine, task_id, "open")

    with Session(engine) as session:
        assert session.get_one(Task, task_id).status == "open"


def test_only_one_task_is_open_at_a_time(engine, task_id):
    with (
        pytest.raises(IntegrityError, match="ix_tasks_one_open"),
        Session(engine) as session,
        session.begin(),
    ):
        session.add(Task(summary="Another task"))


def test_closing_a_task_waits_for_a_change_that_is_still_being_made(
    shop, app_engine, task_id, wait_until_blocked
):
    """Otherwise a change could be saved just after the task was checked."""
    with ThreadPoolExecutor() as pool:
        with Session(app_engine) as worker, worker.begin():
            use_task(worker, task_id)
            worker.add(Refund(order_id=1042, amount_baisa=14_900, reason="Broken"))
            worker.flush()
            closing = pool.submit(close_and_read_log, shop, task_id)
            wait_until_blocked()

        assert closing.result(timeout=10) == ["refunds"]


def close_and_read_log(engine, task_id: int) -> list[str]:
    with Session(engine) as session, session.begin():
        session.execute(text("UPDATE tasks SET status = 'done' WHERE id = :id"), {"id": task_id})
        return list(
            session.scalars(select(ChangeLog.table_name).where(ChangeLog.task_id == task_id))
        )
