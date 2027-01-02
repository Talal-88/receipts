"""A task that is over stays over, so what was checked about it stays true."""

from concurrent.futures import ThreadPoolExecutor
from itertools import permutations

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, joinedload

from receipts.models import ChangeLog, Refund, Task
from receipts.tasks import TaskRunning, WorkStopped, close_task, record_task, run_task, use_task
from receipts.verifier import PlannedRow

STATUSES = ["open", "waiting", "refused", "declined", "done", "failed"]


def refund_under(app_engine, task_id: int) -> None:
    with Session(app_engine) as session, session.begin():
        use_task(session, task_id)
        session.add(Refund(order_id=1042, amount_baisa=14_900, reason="Broken"))


@pytest.mark.parametrize("status", STATUSES[1:])
def test_only_an_open_task_can_change_the_shop(shop, app_engine, status):
    with Session(shop) as session, session.begin():
        session.add(Task(summary="Test task", status=status))

    with pytest.raises(DBAPIError, match=f"cannot change refunds for task 2, which is {status}"):
        refund_under(app_engine, 2)


def test_a_change_cannot_be_booked_on_a_task_that_does_not_exist(shop, app_engine):
    with pytest.raises(DBAPIError, match="cannot change refunds for task 99, which is missing"):
        refund_under(app_engine, 99)


def change_status(engine, old: str, new: str, plan: list) -> Task:
    """Try it without saving anything."""
    with Session(engine, expire_on_commit=False) as session:
        task = Task(summary="Test task", status=old, plan=plan)
        session.add(task)
        session.flush()
        task.status = new
        session.flush()
        session.refresh(task)
        return task


def test_a_task_can_only_go_these_ways(engine):
    possible = set()
    for old, new in permutations(STATUSES, 2):
        try:
            change_status(engine, old, new, plan=["something"])
        except IntegrityError as error:
            assert f"is {old}, so it cannot become {new}" in str(error)
        else:
            possible.add((old, new))

    assert possible == {
        ("waiting", "open"),  # a person said yes
        ("waiting", "declined"),  # a person said no
        ("open", "done"),
        ("open", "failed"),
    }


def test_a_task_without_a_plan_cannot_be_approved(engine):
    with pytest.raises(IntegrityError, match="has no plan to approve"):
        change_status(engine, "waiting", "open", plan=[])

    assert change_status(engine, "waiting", "declined", plan=[]).status == "declined"


def test_the_database_writes_down_when_a_person_answered(engine):
    for answer in ["open", "declined"]:
        assert change_status(engine, "waiting", answer, plan=["something"]).decided_at is not None

    assert change_status(engine, "open", "done", plan=["something"]).decided_at is None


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


PLAN = [
    PlannedRow(
        table="refunds", values={"order_id": 1042, "amount_baisa": 14_900, "reason": "Broken"}
    )
]


def does_the_job(session) -> None:
    session.add(Refund(order_id=1042, amount_baisa=14_900, reason="Broken"))


@pytest.fixture
def run(shop, verifier_engine, app_engine):
    """Run a task with the two real logins, and return it with its receipt."""

    def run_and_load(work) -> Task:
        task_id = run_task(verifier_engine, app_engine, "Refund order 1042", PLAN, work)
        return load(shop, task_id)

    return run_and_load


def load(engine, task_id: int) -> Task:
    with Session(engine) as session:
        return session.get_one(Task, task_id, options=[joinedload(Task.receipt)])


def test_work_that_passes_every_check_gets_a_receipt(run):
    task = run(does_the_job)

    assert (task.status, task.notes) == ("done", [])
    assert len(task.receipt.checks) == 4
    assert all(check["passed"] for check in task.receipt.checks)


def test_work_that_only_claims_to_be_done_gets_none(run):
    task = run(lambda session: "Done! The refund has been sent.")

    assert (task.status, task.receipt) == ("failed", None)
    assert task.notes == [
        "Every planned change was made: "
        "no new row in refunds with amount_baisa 14900, order_id 1042, reason Broken"
    ]


def test_work_that_does_something_else_as_well_is_undone(shop, run):
    def refunds_another_order_too(session):
        does_the_job(session)
        session.add(Refund(order_id=1040, amount_baisa=1_000, reason="While I am here"))

    task = run(refunds_another_order_too)

    assert (task.status, task.receipt) == ("failed", None)
    assert task.notes[-1] == (
        "The work stopped early: Nothing else was changed: insert in refunds, row 4"
    )
    with Session(shop) as session:
        refunded = session.scalars(select(Refund.order_id).order_by(Refund.order_id)).all()
    assert refunded == [1035, 1037]  # only the two that came with the sample shop


def test_an_error_undoes_the_work_and_its_details_stay_in_the_log(run, caplog):
    def refunds_more_than_was_paid(session):
        does_the_job(session)
        session.flush()
        does_the_job(session)

    task = run(refunds_more_than_was_paid)

    assert (task.status, task.receipt) == ("failed", None)
    assert task.notes[-1] == "The work stopped early: IntegrityError"
    assert "0 baisa left to refund" in caplog.text


def test_the_work_can_give_its_own_reason_for_stopping(run):
    def gives_up(session):
        raise WorkStopped("The order was cancelled meanwhile")

    assert run(gives_up).notes[-1] == "The work stopped early: The order was cancelled meanwhile"


def test_what_counts_is_what_was_saved_not_how_the_work_ended(shop, verifier_engine, app_engine):
    """When a connection drops while saving, nobody knows if it was saved. So look."""
    task_id = record_task(verifier_engine, "Refund order 1042", PLAN)
    with Session(app_engine) as session, session.begin():
        use_task(session, task_id)
        does_the_job(session)

    close_task(verifier_engine, task_id, problem="The connection was lost")

    assert load(shop, task_id).status == "done"


@pytest.mark.parametrize(("work", "outcome"), [(does_the_job, "done"), (None, "failed")])
def test_a_task_left_open_by_a_crash_is_checked_before_the_next_one(
    shop, verifier_engine, app_engine, run, work, outcome
):
    interrupted = record_task(verifier_engine, "Refund order 1042", PLAN)
    if work:
        with Session(app_engine) as session, session.begin():
            use_task(session, interrupted)
            work(session)

    run(lambda session: None)

    assert load(shop, interrupted).status == outcome


def test_a_second_run_does_not_start_while_one_is_busy(shop, verifier_engine, app_engine):
    def tries_to_start_another(session):
        with pytest.raises(TaskRunning):
            run_task(verifier_engine, app_engine, "Another task", PLAN, does_the_job)
        does_the_job(session)

    task_id = run_task(verifier_engine, app_engine, "First", PLAN, tries_to_start_another)

    assert load(shop, task_id).status == "done"
