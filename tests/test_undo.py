"""Taking back what a task refunded, and when that is not possible."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fake_claude import pays, plans, reads
from sqlalchemy import select, text
from sqlalchemy.orm import Session, joinedload

from receipts.approvals import approve
from receipts.inbox import handle_email
from receipts.models import Product, Refund, Task
from receipts.refunds import planned_rows, request_refund
from receipts.report import describe_inbox, describe_task
from receipts.rules import RefundRequest
from receipts.tasks import TaskRunning, close_task, only_run, record_task, use_task
from receipts.undo import CannotUndo, undo_task


def asking(order_id: int, amount_baisa: int | None = None) -> RefundRequest:
    return RefundRequest(
        order_id=order_id,
        customer_email="mariam@example.com",
        reason="Broken",
        asked_at=datetime.now(UTC),
        amount_baisa=amount_baisa,
    )


@pytest.fixture
def ask(shop, verifier_engine, app_engine):
    return lambda *request: request_refund(verifier_engine, app_engine, asking(*request))


@pytest.fixture
def undo(shop, verifier_engine, app_engine):
    def run(task_id: int) -> Task:
        number = undo_task(verifier_engine, app_engine, task_id)
        with Session(shop) as session:
            return session.get_one(Task, number, options=[joinedload(Task.receipt)])

    return run


@pytest.fixture
def refunds_that_count(shop):
    """Order numbers, without the refunds of the sample shop."""

    def read() -> list[int]:
        with Session(shop) as session:
            counts = ~Refund.cancellation.has()
            rows = select(Refund.order_id).where(Refund.id > 2, counts).order_by(Refund.id)
            return list(session.scalars(rows))

    return read


def test_an_undo_is_a_task_with_a_receipt_of_its_own(undo, ask, refunds, refunds_that_count):
    refund = ask(1042)

    task = undo(refund)

    assert (task.summary, task.status, task.notes) == ("Undo task 2", "done", [])
    assert task.plan == [{"table": "refund_cancellations", "values": {"refund_id": 3}}]
    assert [check["detail"] for check in task.receipt.checks] == [
        "1 of 1",
        "1 logged, 1 planned",
        "rows compared: 1",
        "order 1042: 0.000 OMR of 14.900 OMR",
    ]
    assert refunds() == [(1042, 14_900, "Broken")]  # nothing was deleted
    assert refunds_that_count() == []


def test_a_task_that_was_undone_says_so(
    shop, client, verifier_engine, app_engine, claude, fake, undo
):
    fake.script = [reads(order_numbers=[1036]), plans((1036, 7_300)), *pays(1036, 7_300)]
    task_id = handle_email(verifier_engine, app_engine, claude, 1)
    assert client.get(f"/api/tasks/{task_id}").json()["undone_by"] is None

    undone = undo(task_id)

    assert client.get(f"/api/tasks/{task_id}").json()["undone_by"] == undone.id
    assert client.get(f"/api/tasks/{undone.id}").json()["undone_by"] is None
    with Session(shop) as session:
        task = session.get_one(Task, task_id)
        assert "\nTask 2: Handle email 1\nDone, undone by task 3\n" in describe_task(session, task)
        assert describe_inbox(session, [task.email]) == (
            "  1  Done, undone by task 3    noura@example.com: Cracked clock"
        )


def test_every_refund_of_a_task_is_taken_back(
    verifier_engine, app_engine, undo, ask, refunds_that_count
):
    ask(1042, 5_000)  # by another task, so it stays
    plan = planned_rows([asking(1040, 8_400), asking(1034, 12_750)])
    both = record_task(verifier_engine, "Two at once", plan, "waiting")
    approve(verifier_engine, app_engine, both)
    assert refunds_that_count() == [1042, 1040, 1034]

    assert undo(both).status == "done"

    assert refunds_that_count() == [1042]


def test_after_an_undo_the_next_refund_waits_for_a_person(
    verifier_engine, app_engine, undo, ask, refunds_that_count, client
):
    """Otherwise the customer would only have to write again to get the money after all."""
    undo(ask(1042))

    right_amount = ask(1042, 9_900)
    assert refunds_that_count() == []
    approve(verifier_engine, app_engine, right_amount)

    assert refunds_that_count() == [1042]
    assert client.get("/api/orders/1042").json()["refunded_baisa"] == 9_900


def test_work_that_was_saved_but_failed_its_check_can_be_undone(
    verifier_engine, app_engine, undo, refunds_that_count
):
    """A refund of the wrong amount, saved by a worker that nobody stopped in time."""
    task_id = record_task(verifier_engine, "Refund order 1042", planned_rows([asking(1042, 5_000)]))
    with Session(app_engine) as session, session.begin():
        use_task(session, task_id)
        session.add(Refund(order_id=1042, amount_baisa=14_900, reason="Broken"))
    close_task(verifier_engine, task_id)
    assert refunds_that_count() == [1042]

    assert undo(task_id).status == "done"

    assert refunds_that_count() == []


def test_what_cannot_be_undone(verifier_engine, undo, ask, refunds_that_count):
    refused, undone = ask(1044), ask(1042)
    undone_by = undo(undone).id
    waiting = ask(1037)

    for task_id, reason in {
        refused: f"Task {refused} changed nothing, so there is nothing to undo",
        waiting: f"Task {waiting} changed nothing, so there is nothing to undo",
        undone: f"Task {undone} was undone before, by task {undone_by}",
        undone_by: f"Only refunds can be undone, and task {undone_by} changed something else",
        1: "Only refunds can be undone, and task 1 changed something else",  # loading the shop
    }.items():
        with pytest.raises(CannotUndo, match=f"^{reason}$"):
            undo(task_id)

    assert refunds_that_count() == []
    with Session(verifier_engine) as session:
        assert session.scalars(select(Task.id)).all() == [1, refused, undone, undone_by, waiting]


def test_a_task_that_did_more_than_refund_is_left_to_a_person(
    verifier_engine, app_engine, undo, refunds_that_count
):
    """Undoing only a part of it would look as if all of it was undone."""
    task_id = record_task(verifier_engine, "Refund order 1042", planned_rows([asking(1042, 5_000)]))
    with Session(app_engine) as session, session.begin():
        use_task(session, task_id)
        session.add(Refund(order_id=1042, amount_baisa=5_000, reason="Broken"))
        session.get_one(Product, 1).stock = 0
    close_task(verifier_engine, task_id)

    with pytest.raises(CannotUndo, match="task 2 changed something else"):
        undo(task_id)

    assert refunds_that_count() == [1042]


@pytest.mark.parametrize(("age", "possible"), [("23:59", True), ("24:01", False)])
def test_there_are_24_hours_to_undo_a_refund(shop, undo, ask, refunds_that_count, age, possible):
    refund = ask(1042)
    with shop.begin() as connection:
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(
            text(f"UPDATE refunds SET created_at = now() - interval '{age}' WHERE id = 3")
        )

    if possible:
        assert undo(refund).status == "done"
    else:
        with pytest.raises(CannotUndo, match="Task 2 is over 24 hours old, so the money counts"):
            undo(refund)
        assert refunds_that_count() == [1042]


def test_clicking_many_times_undoes_it_once(verifier_engine, app_engine, ask, refunds):
    refund = ask(1042)

    def click(_) -> bool:
        try:
            undo_task(verifier_engine, app_engine, refund)
        except (CannotUndo, TaskRunning):
            return False
        return True

    with ThreadPoolExecutor() as pool:
        assert list(pool.map(click, range(8))).count(True) == 1


def test_an_undo_waits_its_turn(verifier_engine, undo, ask, refunds_that_count):
    refund = ask(1042)

    with only_run(verifier_engine), pytest.raises(TaskRunning):
        undo(refund)

    assert refunds_that_count() == [1042]
    assert undo(refund).status == "done"
